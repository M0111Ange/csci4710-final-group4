import argparse, gc, json, math, os, re, sqlite3, sys, time, warnings
from datetime import datetime
import numpy as np
import pandas as pd
import config
import terrain
import zipfill

warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__))


def log(*a):
    print(*a, flush=True)


# MAP PROCESSING 
def geo_imports():
    global gpd, shapely, pyogrio
    import geopandas as gpd
    import shapely
    import pyogrio


def need(path, what):
    if not path or not os.path.exists(path):
        raise FileNotFoundError(f"{what} not found: {path}\n"
                                "Check the path in config.py. The .shp, .shx, .dbf and .prj files "
                                "must be in the same folder.")


def check_columns(path, wanted):
    fields = list(pyogrio.read_info(path)["fields"])
    by_lower = {f.lower(): f for f in fields}
    missing = [c for c in wanted if c and c.lower() not in by_lower]
    if missing:
        raise KeyError(f"{os.path.basename(path)} has no column(s) {missing}.\n"
                       f"Columns in this file: {fields}\nFix the names in config.py.")
    return {by_lower[c.lower()]: c for c in wanted if c}


def read_layer(path, columns=None, **kw):
    if not columns:
        return gpd.read_file(path, engine="pyogrio", **kw)
    real = check_columns(path, columns)
    gdf = gpd.read_file(path, engine="pyogrio", columns=list(real), **kw)
    return gdf.rename(columns=real)

def fix_geoms(gdf):
    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty].copy()
    bad = ~gdf.geometry.is_valid
    if bad.any():
        gdf.loc[bad, "geometry"] = gdf.loc[bad, "geometry"].make_valid()
    return gdf


def fema_number(s):
    s = pd.to_numeric(s, errors="coerce")
    return s.mask(s <= -9998)          


def to_number(s):
    return pd.to_numeric(s.astype(str).str.replace(",", "").str.replace("$", "").str.strip(), errors="coerce")


def clean_text(s):
    s = s.astype(str).str.strip()
    return s.mask(s.isin(["", "nan", "None", "NaN", "<NA>"]))


def web_geojson(geoms, tolerance):
    g = geoms.to_crs(4326).simplify(tolerance, preserve_topology=True)
    g = shapely.set_precision(np.asarray(g.values), 0.00001)
    return [None if (x is None or shapely.is_empty(x)) else shapely.to_geojson(x) for x in g], \
        shapely.bounds(g)


def is_display_area(zone, subtype, sfha):
    return (sfha == "T") | subtype.str.contains("FLOODWAY") | subtype.str.contains("0.2", regex=False) \
        | subtype.str.contains("LEVEE") | zone.str.startswith(("A", "V"))


def process_county(cfg, con, limit=None):
    fips5 = cfg["state_fips"] + cfg["county_fips"]
    t_start = time.time()
    log(f"\n=== {cfg['county_name']} County ({fips5}) ===")

    need(cfg["tract_shp"], "Census tract file")
    tr = read_layer(cfg["tract_shp"], ["STATEFP", "COUNTYFP", "GEOID", "NAMELSAD", "ALAND", "AWATER", "INTPTLAT", "INTPTLON"])
    tr = tr[(tr["STATEFP"] == cfg["state_fips"]) & (tr["COUNTYFP"] == cfg["county_fips"])]
    if cfg.get("area_lonlat"):
        w, s_, e, n = cfg["area_lonlat"]
        tr = tr[to_number(tr["INTPTLON"]).between(w, e) & to_number(tr["INTPTLAT"]).between(s_, n)]
    if tr.empty:
        raise ValueError(f"No tracts for state {cfg['state_fips']} county {cfg['county_fips']} "
                         f"in {cfg['tract_shp']}. Is it the right state's file?")
    tr = fix_geoms(tr)
    work_crs = tr.estimate_utm_crs()     
    tr = tr.to_crs(work_crs)
    x0, y0, x1, y1 = tr.total_bounds
    pad = 3000
    bounds = (x0 - pad, y0 - pad, x1 + pad, y1 + pad)
    geo, _ = web_geojson(tr.geometry, 0.0002)
    pd.DataFrame({"geoid": tr["GEOID"].values, "county_fips": fips5, "tract_name": tr["NAMELSAD"].values,
                  "aland": to_number(tr["ALAND"]).values, "awater": to_number(tr["AWATER"]).values,
                  "lat": to_number(tr["INTPTLAT"]).values, "lon": to_number(tr["INTPTLON"]).values,
                  "geom": geo}).to_sql("staging_tract", con, if_exists="append", index=False)
    log(f"  tracts: {len(tr):,}")

    # FEMA flood areas 
    need(cfg["flood_area_shp"], "FEMA flood area file (S_FLD_HAZ_AR)")
    fa = read_layer(cfg["flood_area_shp"], ["DFIRM_ID", "VERSION_ID", "FLD_AR_ID", "FLD_ZONE", "ZONE_SUBTY", "SFHA_TF", "STATIC_BFE", "DEPTH", "LEN_UNIT"])
    fa = fix_geoms(fa.to_crs(work_crs).cx[bounds[0]:bounds[2], bounds[1]:bounds[3]])
    fa["FLD_ZONE"] = fa["FLD_ZONE"].astype(str).str.strip().str.upper()
    fa["ZONE_SUBTY"] = fa["ZONE_SUBTY"].fillna("").astype(str).str.strip().str.upper()
    fa["SFHA_TF"] = fa["SFHA_TF"].astype(str).str.strip().str.upper()
    fa = fa.drop_duplicates("FLD_AR_ID").reset_index(drop=True)
    fa["area_sqm"] = fa.area
    show = is_display_area(fa["FLD_ZONE"], fa["ZONE_SUBTY"], fa["SFHA_TF"]).to_numpy()
    geo = np.full(len(fa), None, dtype=object)
    bb = np.full((len(fa), 4), np.nan)
    if show.any():
        g, b = web_geojson(fa.geometry[show], 0.00005)
        geo[show] = g
        bb[show] = b
    pd.DataFrame({"fld_ar_id": fa["FLD_AR_ID"], "dfirm_id": fa["DFIRM_ID"], "fld_zone": fa["FLD_ZONE"],
                  "zone_subty": fa["ZONE_SUBTY"], "sfha_tf": fa["SFHA_TF"],
                  "static_bfe": fema_number(fa["STATIC_BFE"]), "depth": fema_number(fa["DEPTH"]),
                  "len_unit": fa["LEN_UNIT"], "area_sqm": fa["area_sqm"], "geom": geo,
                  "min_lon": bb[:, 0], "min_lat": bb[:, 1], "max_lon": bb[:, 2], "max_lat": bb[:, 3]}
                 ).to_sql("staging_flood_area", con, if_exists="append", index=False)
    (fa.groupby("DFIRM_ID")["VERSION_ID"].agg(lambda s: s.dropna().mode().iat[0] if s.notna().any() else None)
       .reset_index().rename(columns={"DFIRM_ID": "dfirm_id", "VERSION_ID": "version_id"})
       .assign(county_fips=fips5).to_sql("staging_flood_map", con, if_exists="append", index=False))
    log(f"  flood areas: {len(fa):,} ({int(show.sum()):,} drawn on the map)")

    # flood areas used in the overlay: skip minimal-hazard zone X 
    moderate_x = fa["ZONE_SUBTY"].str.contains("0.2", regex=False) | fa["ZONE_SUBTY"].str.contains("LEVEE")
    keep = ((fa["FLD_ZONE"] != "X") | moderate_x) & (fa["FLD_ZONE"] != "AREA NOT INCLUDED")
    ov = fa.loc[keep, ["FLD_AR_ID", "geometry"]].reset_index(drop=True)
    ov_geoms = np.asarray(ov.geometry.values)
    ov_ids = ov["FLD_AR_ID"].to_numpy()
    shapely.prepare(ov_geoms)
    del fa
    gc.collect()

    # base flood elevation lines and streams
    bfe = None
    if cfg.get("bfe_shp") and os.path.exists(cfg["bfe_shp"]):
        bfe = read_layer(cfg["bfe_shp"], ["DFIRM_ID", "BFE_LN_ID", "ELEV"])
        bfe = fix_geoms(bfe.to_crs(work_crs).cx[bounds[0]:bounds[2], bounds[1]:bounds[3]])
        bfe = bfe.drop_duplicates("BFE_LN_ID").reset_index(drop=True)
        pd.DataFrame({"bfe_ln_id": bfe["BFE_LN_ID"], "dfirm_id": bfe["DFIRM_ID"], "elev": fema_number(bfe["ELEV"])}
                     ).to_sql("staging_bfe", con, if_exists="append", index=False)
        log(f"  base flood elevation lines: {len(bfe):,}")
    water = None
    if cfg.get("water_line_shp") and os.path.exists(cfg["water_line_shp"]):
        water = fix_geoms(read_layer(cfg["water_line_shp"]).to_crs(work_crs))
        water = water.cx[bounds[0]:bounds[2], bounds[1]:bounds[3]][["geometry"]].reset_index(drop=True)
        log(f"  stream lines: {len(water):,}")
        ter = terrain.setup(cfg, tr, water, work_crs, log, config)      # ground elevation 
        zcta = zipfill.setup(tr, work_crs, log, config, read_layer)      # ZIP code areas 

    # parcels, in pieces 
    need(cfg["parcel_shp"], "Parcel file")
    pcols = {k: v for k, v in cfg["parcel_cols"].items() if v}
    vcols = {k: v for k, v in cfg.get("value_cols", {}).items() if v} if cfg.get("values") == "parcel" else {}
    read_cols = list(dict.fromkeys(list(pcols.values()) + list(vcols.values())))
    check_columns(cfg["parcel_shp"], read_cols)
    total = pyogrio.read_info(cfg["parcel_shp"])["features"]
    if limit:
        total = min(total, limit)
    log(f"  parcels in file: {total:,} (reading {config.CHUNK_SIZE:,} at a time)")

    raster = None
    if cfg.get("depth_raster") and os.path.exists(cfg["depth_raster"]):
        import rasterio
        raster = rasterio.open(cfg["depth_raster"])

    done = 0
    for start in range(0, total, config.CHUNK_SIZE):
        n = min(config.CHUNK_SIZE, total - start)
        p = read_layer(cfg["parcel_shp"], read_cols, skip_features=start, max_features=n)
        if p.crs is None:
            if not cfg.get("parcel_crs"):
                raise ValueError("The parcel file has no coordinate system (.prj). Set parcel_crs in config.py.")
            p = p.set_crs(cfg["parcel_crs"])
        p = p.rename(columns={v: k for k, v in {**pcols, **vcols}.items()})   
        p["local_id"] = normalize_id(p["local_id"], cfg)
        p = fix_geoms(p[p["local_id"].notna()])
        p = p.to_crs(work_crs).reset_index(drop=True)
        p["parcel_id"] = fips5 + "-" + p["local_id"]
        p["area_sqm"] = p.area
        pts = gpd.GeoDataFrame({"i": np.arange(len(p))}, geometry=p.representative_point().values, crs=work_crs)
        ll = pts.to_crs(4326)

        out = pd.DataFrame({"parcel_id": p["parcel_id"], "county_fips": fips5,
                            "area_sqm": p["area_sqm"], "lat": ll.geometry.y.values, "lon": ll.geometry.x.values})
        for c in ["address", "city", "zip"]:
            out[c] = clean_text(p[c]) if c in p else None
        if out["zip"].notna().any():
            out["zip"] = out["zip"].str.split(".").str[0].str.split("-").str[0]
        zipfill.fill(zcta, out, pts)      # empty ZIP -> ZIP area of the point
        acre = to_number(p["acreage"]) if "acreage" in p else pd.Series(np.nan, index=p.index)
        out["acreage"] = acre.where(acre >= 0)
        yr = to_number(p["year_improved"]) if "year_improved" in p else pd.Series(np.nan, index=p.index)
        out["year_improved"] = yr.where((yr >= 1800) & (yr <= 2030))

        # parcel -> tract (a point inside the parcel)
        j = gpd.sjoin(pts, tr[["GEOID", "geometry"]], predicate="within", how="left")
        out["tract_geoid"] = j[~j.index.duplicated()].sort_index()["GEOID"].values
        # parcel -> nearest base flood elevation line (within 500 m)
        out["nearest_bfe_ln_id"] = None
        if bfe is not None and len(bfe):
            k = gpd.sjoin_nearest(pts, bfe[["BFE_LN_ID", "geometry"]], how="left", max_distance=500)
            out["nearest_bfe_ln_id"] = k[~k.index.duplicated()].sort_index()["BFE_LN_ID"].values
        # distance to the nearest river or stream
        out["dist_to_water_m"] = np.nan
        if water is not None and len(water):
            k = gpd.sjoin_nearest(pts, water, how="left", max_distance=25_000, distance_col="d")
            out["dist_to_water_m"] = k[~k.index.duplicated()].sort_index()["d"].values
        # flood depth from the optional raster
        out["flood_depth_ft"] = np.nan
        if raster is not None:
            xy = pts.to_crs(raster.crs.to_wkt())
            vals = np.array([v[0] for v in raster.sample(list(zip(xy.geometry.x, xy.geometry.y)))], dtype=float)
            if raster.nodata is not None:
                vals[vals == raster.nodata] = np.nan
            vals[(vals < 0) | (vals > 200)] = np.nan
            out["flood_depth_ft"] = vals
        out.to_sql("staging_parcel", con, if_exists="append", index=False)
        if ter is not None:
            terrain.features(ter, out, pts).to_sql("staging_terrain", con, if_exists="append", index=False)

        # parcel x flood area overlay: how many square meters of each parcel lie in each flood area
        if len(ov):
            pairs = gpd.sjoin(p[["parcel_id", "area_sqm", "geometry"]], ov[["geometry"]], predicate="intersects", how="inner")
            if len(pairs):
                ridx = pairs["index_right"].to_numpy()
                pg, fg = np.asarray(pairs.geometry.values), ov_geoms[ridx]
                overlap = pairs["area_sqm"].to_numpy(dtype=float).copy()
                edge = ~shapely.contains(fg, pg)           
                if edge.any():
                    try:
                        overlap[edge] = shapely.area(shapely.intersection(pg[edge], fg[edge]))
                    except shapely.errors.GEOSException:
                        overlap[edge] = shapely.area(shapely.intersection(
                            shapely.make_valid(pg[edge]), shapely.make_valid(fg[edge]), grid_size=0.01))
                pf = pd.DataFrame({"parcel_id": pairs["parcel_id"].to_numpy(), "fld_ar_id": ov_ids[ridx], "overlap_sqm": overlap})
                pf[pf["overlap_sqm"] > 0.01].to_sql("staging_parcel_flood", con, if_exists="append", index=False)

        # North Carolina
        if vcols:
            v = pd.DataFrame({"parcel_id": p["parcel_id"], "tax_year": cfg.get("tax_year_default"), "state_fips": cfg["state_fips"]})
            for k in ["land_value", "building_value", "total_value"]:
                v[k] = to_number(p[k]) if k in p else np.nan
            v["land_use_code"] = clean_text(p["land_use_code"]).str.upper() if "land_use_code" in p else None
            v.to_sql("staging_value", con, if_exists="append", index=False)

        con.commit()
        done += n
        log(f"  parcels: {done:,} / {total:,} done  ({time.time() - t_start:,.0f} s)")
        del p, pts, ll, out
        gc.collect()

    # Harris County / HCAD
    if cfg.get("values") == "appraisal":
        load_appraisal(cfg, fips5, con)
    log(f"  {cfg['county_name']} finished in {(time.time() - t_start) / 60:,.1f} min")


def normalize_id(ids, cfg):
    ids = clean_text(ids)
    if cfg.get("id_style") != "hawaii_tmk":
        return ids
    d = ids.str.replace(r"\.0+$", "", regex=True).str.replace(r"\D", "", regex=True)
    d = d.where(d.str.len() != 12, d.str[:8])
    d = d.where(d.str.len() != 9, d.str[-8:])
    return d.str.zfill(8).where(d.str.len() > 0)


def col_name(c):
    return str(c).replace("\ufeff", "").replace("ï»¿", "").strip()


def load_appraisal(cfg, fips5, con):
    paths = cfg.get("appraisal_file")
    paths = [paths] if isinstance(paths, str) else list(paths or [])
    paths = [p for p in paths if os.path.exists(p)]
    if not paths:
        log(f"  NOTE: appraisal file not found ({cfg.get('appraisal_file')}).\n"
            "        Property values and land use will be empty. See README, 'Adding property values'.")
        return
    a = cfg["appraisal_cols"]
    sep = cfg.get("appraisal_sep", "\t")
    add_up = cfg.get("appraisal_sum", False)      
    parts, n = [], 0
    for path in paths:
        header = [col_name(c) for c in pd.read_csv(path, sep=sep, nrows=0, encoding="latin-1").columns]
        missing = [v for v in a.values() if v and v not in header]
        if missing:
            raise KeyError(f"{os.path.basename(path)} has no column(s) {missing}.\nColumns in the file: {header}\n"
                           "Fix appraisal_cols in config.py.")
        wanted = {v for v in a.values() if v}
        for chunk in pd.read_csv(path, sep=sep, dtype=str, encoding="latin-1", quoting=3, on_bad_lines="skip",
                                usecols=lambda c: col_name(c) in wanted, chunksize=250_000):
            chunk.columns = [col_name(c) for c in chunk.columns]
            chunk = chunk.rename(columns={v: k for k, v in a.items() if v})
            v = pd.DataFrame({"parcel_id": fips5 + "-" + normalize_id(chunk["local_id"], cfg), "state_fips": cfg["state_fips"]})
            ty = to_number(chunk["tax_year"]) if "tax_year" in chunk else pd.Series(np.nan, index=chunk.index)
            v["tax_year"] = ty.fillna(cfg.get("tax_year_default", 2025)).astype(int)
            for k in ["land_value", "building_value", "total_value"]:
                v[k] = to_number(chunk[k]) if k in chunk else np.nan
            v["total_value"] = v["total_value"].fillna(v["land_value"].fillna(0) + v["building_value"].fillna(0))
            v["land_use_code"] = clean_text(chunk["land_use_code"]).str.upper() if "land_use_code" in chunk else None
            v = v[v["parcel_id"].notna()]
            n += len(v)
            if add_up:
                v["row_id"] = chunk.loc[v.index, "row_id"] if "row_id" in chunk else None
                parts.append(v)
            else:
                v.to_sql("staging_value", con, if_exists="append", index=False)
    if add_up and parts:
        v = pd.concat(parts, ignore_index=True)
        if v["row_id"].notna().any():
            v = v.drop_duplicates("row_id")                    
        v = (v.groupby(["parcel_id", "tax_year"], as_index=False)
               .agg(state_fips=("state_fips", "first"), land_value=("land_value", "sum"), building_value=("building_value", "sum"), total_value=("total_value", "sum"),
                    land_use_code=("land_use_code", "first")))
        v.to_sql("staging_value", con, if_exists="append", index=False)
        log(f"  appraisal rows read: {n:,}, added up into {len(v):,} properties")
    else:
        log(f"  appraisal rows read: {n:,}")
    con.commit()


# LOAD (SQL)
STAGING_DDL = """
CREATE TABLE IF NOT EXISTS staging_tract (geoid TEXT, county_fips TEXT, tract_name TEXT, aland REAL,
    awater REAL, lat REAL, lon REAL, geom TEXT);
CREATE TABLE IF NOT EXISTS staging_flood_map (dfirm_id TEXT, version_id TEXT, county_fips TEXT);
CREATE TABLE IF NOT EXISTS staging_flood_area (fld_ar_id TEXT, dfirm_id TEXT, fld_zone TEXT, zone_subty TEXT,
    sfha_tf TEXT, static_bfe REAL, depth REAL, len_unit TEXT, area_sqm REAL, geom TEXT,
    min_lon REAL, min_lat REAL, max_lon REAL, max_lat REAL);
CREATE TABLE IF NOT EXISTS staging_bfe (bfe_ln_id TEXT, dfirm_id TEXT, elev REAL);
CREATE TABLE IF NOT EXISTS staging_parcel (parcel_id TEXT, county_fips TEXT, area_sqm REAL, lat REAL, lon REAL,
    address TEXT, city TEXT, zip TEXT, acreage REAL, year_improved REAL, tract_geoid TEXT,
    nearest_bfe_ln_id TEXT, dist_to_water_m REAL, flood_depth_ft REAL);
CREATE TABLE IF NOT EXISTS staging_parcel_flood (parcel_id TEXT, fld_ar_id TEXT, overlap_sqm REAL);
CREATE TABLE IF NOT EXISTS staging_value (parcel_id TEXT, state_fips TEXT, tax_year INTEGER, land_value REAL,
    building_value REAL, total_value REAL, land_use_code TEXT);
"""

FLOOD_ZONES = [
    ("A", "High risk (1% annual chance), no base flood elevation"),
    ("AE", "High risk (1% annual chance), with base flood elevation"),
    ("AH", "High risk, shallow ponding (1 to 3 ft)"),
    ("AO", "High risk, shallow sheet flow (1 to 3 ft)"),
    ("AR", "High risk, flood protection being restored"),
    ("A99", "High risk, protection system under construction"),
    ("V", "High risk coastal area with wave action"),
    ("VE", "High risk coastal area with wave action, with base flood elevation"),
    ("X", "Moderate (0.2% annual chance) or minimal risk"),
    ("D", "Possible but undetermined risk"),
    ("OPEN WATER", "Open water"),
    ("AREA NOT INCLUDED", "Not studied by FEMA"),
]

LOAD_SQL = """
INSERT OR IGNORE INTO census_tract (geoid, county_fips, tract_name, land_area_sqm, water_area_sqm, center_lat, center_lon, geom_geojson)
SELECT geoid, county_fips, tract_name,
       CASE WHEN aland >= 0 THEN aland END, CASE WHEN awater >= 0 THEN awater END, lat, lon, geom
FROM staging_tract;

INSERT OR IGNORE INTO flood_map (dfirm_id, county_fips, version_id)
SELECT dfirm_id, county_fips, version_id FROM staging_flood_map;

INSERT OR IGNORE INTO flood_zone_type (fld_zone, description)
SELECT DISTINCT fld_zone, 'Other FEMA zone' FROM staging_flood_area;

INSERT OR IGNORE INTO flood_area (fld_ar_id, dfirm_id, fld_zone, zone_subty, sfha_tf, static_bfe, depth,
                                  len_unit, area_sqm, geom_geojson, min_lon, min_lat, max_lon, max_lat)
SELECT s.fld_ar_id, s.dfirm_id, s.fld_zone, s.zone_subty,
       CASE WHEN s.sfha_tf IN ('T', 'F') THEN s.sfha_tf END, s.static_bfe, s.depth, s.len_unit,
       CASE WHEN s.area_sqm >= 0 THEN s.area_sqm END, s.geom, s.min_lon, s.min_lat, s.max_lon, s.max_lat
FROM staging_flood_area s JOIN flood_map m ON m.dfirm_id = s.dfirm_id;

INSERT OR IGNORE INTO bfe_line (bfe_ln_id, dfirm_id, elev)
SELECT b.bfe_ln_id, b.dfirm_id, b.elev FROM staging_bfe b JOIN flood_map m ON m.dfirm_id = b.dfirm_id;

CREATE TEMP TABLE parcel_merged AS
SELECT parcel_id, county_fips, tract_geoid, address, city, zip, acreage, year_improved,
       MAX(area_sqm) AS biggest, SUM(area_sqm) AS area_sqm, lat, lon, flood_depth_ft, dist_to_water_m,
       nearest_bfe_ln_id
FROM staging_parcel GROUP BY parcel_id;

INSERT INTO parcel (parcel_id, county_fips, tract_geoid, address, city, zip, acreage, year_improved, area_sqm,
                    lat, lon, flood_depth_ft, dist_to_water_m, nearest_bfe_ln_id)
SELECT g.parcel_id, g.county_fips, t.geoid, g.address, g.city, g.zip,
       CASE WHEN g.acreage >= 0 THEN g.acreage END, CAST(g.year_improved AS INTEGER),
       CASE WHEN g.area_sqm >= 0 THEN g.area_sqm END, g.lat, g.lon,
       CASE WHEN g.flood_depth_ft >= 0 THEN g.flood_depth_ft END,
       CASE WHEN g.dist_to_water_m >= 0 THEN g.dist_to_water_m END, b.bfe_ln_id
FROM parcel_merged g
LEFT JOIN census_tract t ON t.geoid = g.tract_geoid
LEFT JOIN bfe_line b ON b.bfe_ln_id = g.nearest_bfe_ln_id;
DROP TABLE parcel_merged;

INSERT INTO parcel_flood (parcel_id, fld_ar_id, overlap_sqm, overlap_percent)
SELECT s.parcel_id, s.fld_ar_id, SUM(s.overlap_sqm),
       MIN(100.0, 100.0 * SUM(s.overlap_sqm) / NULLIF(p.area_sqm, 0))
FROM staging_parcel_flood s
JOIN parcel p ON p.parcel_id = s.parcel_id
JOIN flood_area f ON f.fld_ar_id = s.fld_ar_id
GROUP BY s.parcel_id, s.fld_ar_id
HAVING 100.0 * SUM(s.overlap_sqm) / NULLIF(p.area_sqm, 0) >= :min_overlap;

INSERT OR IGNORE INTO parcel_value (parcel_id, tax_year, land_value, building_value, total_value, land_use_code)
SELECT v.parcel_id, v.tax_year,
       CASE WHEN v.land_value >= 0 THEN v.land_value END,
       CASE WHEN v.building_value >= 0 THEN v.building_value END,
       CASE WHEN v.total_value >= 0 THEN v.total_value END,
       l.land_use_code
FROM staging_value v
JOIN parcel p  ON p.parcel_id = v.parcel_id
LEFT JOIN land_use l ON l.land_use_code = v.land_use_code;
"""


def load_from_staging(con, counties):
    log("\nLoading tables ...")
    t0 = time.time()
    con.executemany("INSERT OR IGNORE INTO state VALUES (?, ?)",
                    [(s, config.STATES[s]) for s in sorted({c["state_fips"] for c in counties})])
    con.executemany("INSERT OR IGNORE INTO county VALUES (?, ?, ?)",
                    [(c["state_fips"] + c["county_fips"], c["county_name"], c["state_fips"]) for c in counties])
    con.executemany("INSERT OR IGNORE INTO flood_zone_type VALUES (?, ?)", FLOOD_ZONES)
    lu = {}
    for code, st in con.execute("SELECT DISTINCT land_use_code, state_fips FROM staging_value "
                                "WHERE land_use_code IS NOT NULL AND land_use_code <> ''"):
        rule = config.LAND_USE_RULES.get(st)
        group, name = rule(code) if rule else ("Other", f"Code {code}")
        lu.setdefault(code, (code, name, group))
    con.executemany("INSERT OR IGNORE INTO land_use VALUES (?, ?, ?)", list(lu.values()))
    for stmt in [s for s in LOAD_SQL.split(";\n") if s.strip()]:
        con.execute(stmt, {"min_overlap": config.MIN_OVERLAP_PCT} if ":min_overlap" in stmt else {})
    con.commit()
    for t in ["census_tract", "flood_area", "bfe_line", "parcel", "parcel_value", "parcel_flood"]:
        log(f"  {t:13s} {con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]:>12,}")
    log(f"  done in {time.time() - t0:,.0f} s")


# RISK SCORE 
RISK_SQL = """
WITH per_area AS (
    SELECT pf.parcel_id, fa.fld_zone, fa.sfha_tf, fa.is_floodway, pf.overlap_percent,
           CASE WHEN fa.is_floodway = 1   THEN 100
                WHEN fa.fld_zone LIKE 'V%'   THEN 95
                WHEN fa.sfha_tf = 'T'   THEN 80
                WHEN fa.zone_subty LIKE '%0.2 PCT%'
                  OR fa.zone_subty LIKE '%LEVEE%'  THEN 40
                WHEN fa.fld_zone = 'D'  THEN 25
                ELSE 10 END AS points
    FROM parcel_flood pf
    JOIN flood_area fa ON fa.fld_ar_id = pf.fld_ar_id
),
per_parcel AS (
    SELECT p.parcel_id, p.flood_depth_ft,
           COALESCE(SUM(CASE WHEN a.sfha_tf = 'T' THEN a.overlap_percent END), 0) AS sfha_pct,
           COALESCE(MAX(a.is_floodway), 0)  AS fw,
           COALESCE(MAX(CASE WHEN a.points = 40 THEN 1 ELSE 0 END), 0) AS moderate,
           COUNT(DISTINCT a.fld_zone)
             + CASE WHEN COUNT(a.parcel_id) > 0 AND SUM(a.overlap_percent) < 95 THEN 1 ELSE 0 END AS n_zones,
           COALESCE(MAX(a.points * (0.5 + 0.5 * a.overlap_percent / 100.0)), 5) AS base
    FROM parcel p
    LEFT JOIN per_area a ON a.parcel_id = p.parcel_id
    GROUP BY p.parcel_id
),
scored AS (
    SELECT *, ROUND(MIN(100, base + COALESCE(MIN(20, flood_depth_ft * 4), 0)), 1) AS score FROM per_parcel
)
INSERT INTO parcel_risk (parcel_id, in_sfha, in_floodway, in_moderate, sfha_overlap_pct,
                         n_zone_types, risk_score, risk_class)
SELECT parcel_id, CASE WHEN sfha_pct >= :min_pct THEN 1 ELSE 0 END, fw, moderate, MIN(sfha_pct, 100),
       n_zones, score,
       CASE WHEN score >= 70 THEN 'High' WHEN score >= 35 THEN 'Moderate' ELSE 'Low' END
FROM scored
"""


def compute_risk(con):
    log("\nComputing risk scores ...")
    t0 = time.time()
    con.execute("DELETE FROM parcel_risk")
    con.execute(RISK_SQL, {"min_pct": config.SFHA_MIN_PCT})
    con.commit()
    for cls, n in con.execute("SELECT risk_class, COUNT(*) FROM parcel_risk GROUP BY risk_class"):
        log(f"  {cls:9s} {n:>12,}")
    log(f"  done in {time.time() - t0:,.0f} s")


# MODEL (scikit-learn)
def train_model(con):
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.model_selection import GroupShuffleSplit
    from sklearn.metrics import (roc_auc_score, precision_score, recall_score, accuracy_score, f1_score, confusion_matrix, classification_report, precision_recall_curve,
                                 average_precision_score)
    log("\nTraining the prediction model ...")
    t0 = time.time()
    data = pd.read_sql_query("""
        SELECT p.parcel_id, COALESCE(p.tract_geoid, 'none') AS tract_geoid, p.lat, p.lon, p.acreage,
               p.year_improved, p.area_sqm, p.flood_depth_ft, p.dist_to_water_m,
               t.water_area_sqm * 1.0 / NULLIF(t.land_area_sqm + t.water_area_sqm, 0) AS tract_water_frac,
               v.total_value, v.building_value, lu.land_use_group, r.in_sfha,
               pt.elev_m, pt.hand_m, pt.relief_m
        FROM parcel p
        JOIN parcel_risk r  ON r.parcel_id = p.parcel_id
        LEFT JOIN parcel_terrain pt ON pt.parcel_id = p.parcel_id
        LEFT JOIN census_tract t   ON t.geoid = p.tract_geoid
        LEFT JOIN v_latest_value v ON v.parcel_id = p.parcel_id
        LEFT JOIN land_use lu  ON lu.land_use_code = v.land_use_code""", con)
    num = ["lat", "lon", "acreage", "year_improved", "area_sqm", "flood_depth_ft", "dist_to_water_m",
           "tract_water_frac", "total_value", "building_value", "elev_m", "hand_m", "relief_m"]
    for c in num:
        data[c] = pd.to_numeric(data[c], errors="coerce")
    data["log_value"] = np.log1p(data["total_value"])
    data["log_building"] = np.log1p(data["building_value"])
    X = pd.concat([data[["lat", "lon", "acreage", "year_improved", "area_sqm", "flood_depth_ft", "dist_to_water_m", "tract_water_frac",   "log_value", "log_building",
                        "elev_m", "hand_m", "relief_m"]],
                   pd.get_dummies(data["land_use_group"], prefix="use", dummy_na=True, dtype=float)], axis=1)
    X = X.loc[:, X.notna().any() & (X.nunique() > 1)]
    y = data["in_sfha"].to_numpy()
    info = {"features": list(X.columns), "parcels": int(len(X)), "share_high_risk": float(y.mean()) if len(y) else 0}
    if len(np.unique(y)) < 2 or len(X) < 200:
        log("  not enough variety to train a model; skipped")
        return info
    
    tr, te = next(GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=5710).split(X, y, groups=data["tract_geoid"]))

    def new_model():
        return HistGradientBoostingClassifier(max_iter=300, learning_rate=0.1, random_state=5710)
    fit_i, val_i = next(GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=5711) .split(X.iloc[tr], y[tr], groups=data["tract_geoid"].iloc[tr]))
    fit_i, val_i = tr[fit_i], tr[val_i]
    model = new_model().fit(X.iloc[fit_i], y[fit_i])
    pv = model.predict_proba(X.iloc[val_i])[:, 1]
    pr, rc, th = precision_recall_curve(y[val_i], pv)
    f1s = 2 * pr[:-1] * rc[:-1] / np.maximum(pr[:-1] + rc[:-1], 1e-9)
    cut = float(th[np.argmax(f1s)]) if len(th) else 0.5
    info["threshold"] = round(cut, 3)
    model = new_model().fit(X.iloc[tr], y[tr])
    prob = model.predict_proba(X.iloc[te])[:, 1]
    yt, yp = y[te], (prob >= cut).astype(int)

    def scores(yt, yp, prob):
        out = dict(accuracy=accuracy_score(yt, yp), precision=precision_score(yt, yp, zero_division=0), recall=recall_score(yt, yp, zero_division=0), f1=f1_score(yt, yp, zero_division=0))
        out = {k: round(float(v), 3) for k, v in out.items()}
        two = len(np.unique(yt)) == 2
        out["auc"] = round(float(roc_auc_score(yt, prob)), 3) if two else None
        out["pr_auc"] = round(float(average_precision_score(yt, prob)), 3) if two else None
        out["base_rate"] = round(float(np.mean(yt)), 3)     
        out["test_parcels"] = int(len(yt))
        return out

    at_half = scores(yt, (prob >= 0.5).astype(int), prob)
    info["at_0_5"] = {k: at_half[k] for k in ["accuracy", "precision", "recall", "f1"]}
    info.update(scores(yt, yp, prob))
    tn, fp, fn, tp = confusion_matrix(yt, yp, labels=[0, 1]).ravel()
    info["confusion"] = dict(true_negative=int(tn), false_positive=int(fp), false_negative=int(fn), true_positive=int(tp))
    info["report"] = classification_report(yt, yp, labels=[0, 1], zero_division=0, target_names=["Not high-risk", "High-risk (SFHA)"], digits=3)
    county_of = data["parcel_id"].str[:5].to_numpy()[te]
    info["by_county"] = {}
    for f in sorted(set(county_of)):
        k = county_of == f
        info["by_county"][f] = scores(yt[k], yp[k], prob[k])
    log(f"  test on unseen tracts (25% of tracts held out), cut-off {info['threshold']}:")
    log(f"    accuracy {info['accuracy']}  precision {info['precision']}  recall {info['recall']}  "
        f"F1 {info['f1']}  ROC AUC {info['auc']}  PR AUC {info['pr_auc']}")
    log(f"    (a random guess would have precision {info['base_rate']})")
    log("    " + info["report"].replace("\n", "\n    "))
    
    model.fit(X, y)
    pd.DataFrame({"parcel_id": data["parcel_id"], "p": model.predict_proba(X)[:, 1]}) \
        .to_sql("tmp_pred", con, if_exists="replace", index=False)
    try:
        con.execute("UPDATE parcel_risk SET ml_probability = t.p FROM tmp_pred t "
                    "WHERE t.parcel_id = parcel_risk.parcel_id")
    except sqlite3.OperationalError:          
        con.execute("CREATE INDEX tmp_pred_i ON tmp_pred(parcel_id)")
        con.execute("UPDATE parcel_risk SET ml_probability = "
                    "(SELECT p FROM tmp_pred t WHERE t.parcel_id = parcel_risk.parcel_id)")
    con.execute("DROP TABLE tmp_pred")
    con.commit()
    log(f"  done in {time.time() - t0:,.0f} s")
    return info


# PLACES: streets, cities and ZIP codes people can search for
UNIT_RE = re.compile(r"\s+(APT|APARTMENT|UNIT|STE|SUITE|BLDG|BUILDING|LOT|SPC|SP|RM|FL)\b.*$|\s*#.*$")
HOUSE_NO = re.compile(r"^\d+[A-Z]?(-\d+[A-Z]?)?$")


def street_of(address):
    if not address:
        return None
    a = UNIT_RE.sub("", " ".join(str(address).upper().replace(".", " ").replace(",", " ").split()))
    words = a.split()
    while words and (HOUSE_NO.match(words[0]) or re.match(r"^\d+/\d+$", words[0])):
        words.pop(0)
    s = " ".join(words)
    return s if s and not s.isdigit() else None


def build_places(con):
    log("\nBuilding the place search (streets, cities, ZIP codes) ...")
    cols = [r[1] for r in con.execute("PRAGMA table_info(parcel)")]
    if "street" not in cols:                      
        con.execute("ALTER TABLE parcel ADD COLUMN street TEXT")
        con.execute("CREATE INDEX IF NOT EXISTS idx_parcel_street ON parcel(county_fips, street)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_parcel_city ON parcel(county_fips, city)")
    cur = con.execute("SELECT rowid, address FROM parcel WHERE address IS NOT NULL")
    n = 0
    while True:
        batch = cur.fetchmany(200_000)
        if not batch:
            break
        con.executemany("UPDATE parcel SET street = ? WHERE rowid = ?", [(street_of(a), rid) for rid, a in batch])
        n += len(batch)
    con.commit()
    con.executescript(open(os.path.join(HERE, "sql", "04_places.sql")).read())
    con.commit()
    for kind, k in con.execute("SELECT kind, COUNT(*) FROM place GROUP BY kind"):
        log(f"  {kind}: {k:,} places")
    log(f"  street names read from {n:,} addresses")


# SEARCH INDEX AND CLEAN-UP
def finish(con, model_info, counties):
    log("\nBuilding the address search index and cleaning up ...")
    con.execute("INSERT INTO parcel_search(parcel_search) VALUES('rebuild')")
    for t in ["staging_tract", "staging_flood_map", "staging_flood_area", "staging_bfe", "staging_parcel",
              "staging_parcel_flood", "staging_value"]:
        con.execute(f"DROP TABLE IF EXISTS {t}")
    con.commit()
    con.execute("ANALYZE")
    con.commit()
    con.execute("VACUUM")
    meta = {"built": datetime.now().strftime("%B %d, %Y %H:%M"),
            "counties": [c["county_name"] for c in counties],
            "parcels": con.execute("SELECT COUNT(*) FROM parcel").fetchone()[0],
            "has_values": con.execute("SELECT COUNT(*) FROM parcel_value").fetchone()[0] > 0,
            "sfha_min_pct": config.SFHA_MIN_PCT, "model": model_info}
    with open(os.path.splitext(config.DB_PATH)[0] + "_meta.json", "w") as f:
        json.dump(meta, f, indent=1)
    log(f"  database: {config.DB_PATH} ({os.path.getsize(config.DB_PATH) / 1e6:,.0f} MB)")


def main():
    ap = argparse.ArgumentParser(description="Build the flood risk database")
    ap.add_argument("--counties", nargs="*", help="county names to build (default: all with files)")
    ap.add_argument("--limit", type=int, default=None, help="parcels per county, for a quick test only")
    ap.add_argument("--skip-model", action="store_true", help="skip the machine learning step")
    ap.add_argument("--places-only", action="store_true",
                    help="only (re)build the street / city / ZIP search in an existing database")
    args = ap.parse_args()

    if args.places_only:
        if not os.path.exists(config.DB_PATH):
            sys.exit(f"No database at {config.DB_PATH}. Build it first.")
        con = sqlite3.connect(config.DB_PATH)
        build_places(con)
        con.execute("ANALYZE")
        con.commit()
        con.close()
        log("Done. Start the website with:  python app.py")
        return

    geo_imports()
    t0 = time.time()
    counties = [c for c in config.COUNTIES if not args.counties or c["county_name"] in args.counties]
    ready = []
    for c in counties:
        if os.path.exists(c["parcel_shp"]):
            ready.append(c)
        else:
            log(f"Skipping {c['county_name']}: parcel file not found ({c['parcel_shp']})")
    if not ready:
        sys.exit("No county has its files in place. Check DATA in config.py.")

    if os.path.exists(config.DB_PATH):
        os.remove(config.DB_PATH)
    con = sqlite3.connect(config.DB_PATH)
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = OFF")
    con.execute("PRAGMA synchronous = OFF")
    con.execute("PRAGMA cache_size = -400000")
    con.executescript(open(os.path.join(HERE, "sql", "01_schema.sql")).read())
    con.executescript(STAGING_DDL)

    for c in ready:
        process_county(c, con, args.limit)
    load_from_staging(con, ready)
    terrain.load(con, log)
    compute_risk(con)
    info = {} if args.skip_model else train_model(con)
    build_places(con)
    finish(con, info, ready)
    bad = con.execute("PRAGMA foreign_key_check").fetchall()
    log(f"  broken foreign keys: {len(bad)} (0 is good)")
    con.close()
    log(f"\nAll done in {(time.time() - t0) / 60:,.1f} minutes. Start the website with:  python app.py")


if __name__ == "__main__":
    main()
