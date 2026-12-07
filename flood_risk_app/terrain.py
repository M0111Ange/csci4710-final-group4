import glob
import math
import os
import urllib.request
import warnings
import numpy as np
import pandas as pd

TILE_URL = "https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/1/TIFF/current/{t}/USGS_1_{t}.tif"
RELIEF_RADIUS_M = 500
STREAM_STEP_M = 50          # one stream point every 50 m
STREAM_SEARCH_M = 3000      # look for streams within 3 km


def tile_names(w, s, e, n):
    names = []
    for lat in range(math.floor(s), math.ceil(n)):
        for lon in range(math.floor(w), math.ceil(e)):
            top = lat + 1
            names.append((f"n{top:02d}" if top >= 0 else f"s{-top:02d}") + (f"w{-lon:03d}" if lon < 0 else f"e{lon:03d}"))
    return names


def dem_files(folder, lonlat_bounds, log):
    files = sorted(glob.glob(os.path.join(folder, "*.tif")) + glob.glob(os.path.join(folder, "*.TIF")))
    if files:
        log(f"  elevation: using {len(files)} file(s) in {folder}")
        return files
    os.makedirs(folder, exist_ok=True)
    for t in tile_names(*lonlat_bounds):
        dest = os.path.join(folder, f"USGS_1_{t}.tif")
        try:
            log(f"  elevation: downloading USGS tile {t} ...")
            urllib.request.urlretrieve(TILE_URL.format(t=t), dest + ".part")
            os.replace(dest + ".part", dest)
            files.append(dest)
        except Exception as e:                  
            log(f"  elevation: tile {t} not available ({e})")
            if os.path.exists(dest + ".part"):
                os.remove(dest + ".part")
    return files


class Heights:
    def __init__(self, files, lonlat_bounds):
        import rasterio
        from rasterio.windows import from_bounds
        from scipy.ndimage import uniform_filter
        from pyproj import Transformer
        w, s, e, n = lonlat_bounds
        mid_lat = math.radians((s + n) / 2)
        self.parts = []
        for f in files:
            with rasterio.open(f) as src:
                to_r = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
                xs, ys = to_r.transform([w, e, w, e], [s, s, n, n])
                left, bottom = max(min(xs), src.bounds.left), max(min(ys), src.bounds.bottom)
                right, top = min(max(xs), src.bounds.right), min(max(ys), src.bounds.top)
                if left >= right or bottom >= top:
                    continue
                win = from_bounds(left, bottom, right, top, src.transform).round_offsets().round_lengths()
                if win.width < 2 or win.height < 2:
                    continue
                a = src.read(1, window=win, masked=True).astype("float32").filled(np.nan)
                tf = src.window_transform(win)
            a[(a < -100) | (a > 9000)] = np.nan
            px = abs(tf.a) * (111_320 * math.cos(mid_lat) if src.crs.is_geographic else 1.0)
            size = max(3, int(round(2 * RELIEF_RADIUS_M / px)) | 1)
            ok = np.isfinite(a)
            mean = uniform_filter(np.where(ok, a, 0).astype("float32"), size) / \
                np.maximum(uniform_filter(ok.astype("float32"), size), 1e-6)
            self.parts.append((to_r, (tf.c, tf.a, tf.f, tf.e), a, (a - mean).astype("float32")))

    def sample(self, lon, lat):
        lon, lat = np.asarray(lon, float), np.asarray(lat, float)
        elev = np.full(len(lon), np.nan, "float32")
        rel = elev.copy()
        for to_r, (c, a_, f, e_), a, r in self.parts:
            x, y = to_r.transform(lon, lat)
            col = np.floor((np.asarray(x) - c) / a_).astype(np.int64)
            row = np.floor((np.asarray(y) - f) / e_).astype(np.int64)
            m = (row >= 0) & (row < a.shape[0]) & (col >= 0) & (col < a.shape[1]) & np.isnan(elev)
            elev[m] = a[row[m], col[m]]
            rel[m] = r[row[m], col[m]]
        return elev, rel


def setup(cfg, tracts, water, work_crs, log, config):
    if not getattr(config, "USE_ELEVATION", True):
        return None
    try:
        import rasterio  
        from scipy.spatial import cKDTree
        from pyproj import Transformer
        import shapely
    except ImportError as e:
        log(f"  elevation: skipped ({e}). Install rasterio to use it.")
        return None
    w, s, e, n = tracts.to_crs(4326).total_bounds
    box = (w - 0.02, s - 0.02, e + 0.02, n + 0.02)
    folder = cfg.get("dem_folder") or os.path.join(os.path.dirname(cfg["parcel_shp"]), "dem")
    files = dem_files(folder, box, log)
    if not files:
        log("  elevation: no files, so the model is trained without elevation for this county")
        return None
    h = Heights(files, box)
    if not h.parts:
        log("  elevation: the files do not cover this county; skipped")
        return None
    ter = {"heights": h, "tree": None}
    if water is not None and len(water):
        lines = water.geometry.explode(index_parts=False)
        lines = lines[~lines.is_empty]
        lens = lines.length.to_numpy()
        reps = np.maximum(1, np.ceil(lens / STREAM_STEP_M).astype(int) + 1)
        geoms = np.repeat(np.asarray(lines.values), reps)
        dist = np.concatenate([np.linspace(0, L, k) for L, k in zip(lens, reps)])
        pts = shapely.line_interpolate_point(geoms, dist)
        xs, ys = shapely.get_x(pts), shapely.get_y(pts)
        lon, lat = Transformer.from_crs(work_crs, "EPSG:4326", always_xy=True).transform(xs, ys)
        se, _ = h.sample(lon, lat)
        ok = np.isfinite(se)
        if ok.any():
            ter["tree"] = cKDTree(np.c_[xs[ok], ys[ok]])
            ter["stream_elev"] = np.append(se[ok], np.nan)        
        log(f"  elevation: {int(ok.sum()):,} stream points with a height")
    return ter


def features(ter, out, pts):
    elev, rel = ter["heights"].sample(out["lon"].to_numpy(), out["lat"].to_numpy())
    hand = np.full(len(elev), np.nan, "float32")
    if ter["tree"] is not None:
        _, idx = ter["tree"].query(np.c_[pts.geometry.x.to_numpy(), pts.geometry.y.to_numpy()], k=8, distance_upper_bound=STREAM_SEARCH_M)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)          # parcels with no stream nearby
            hand = elev - np.nanmin(ter["stream_elev"][idx], axis=1)
    return pd.DataFrame({"parcel_id": out["parcel_id"].to_numpy(), "elev_m": elev,
                         "hand_m": hand, "relief_m": rel})


def load(con, log):
    con.execute("""CREATE TABLE IF NOT EXISTS parcel_terrain (
                       parcel_id TEXT PRIMARY KEY REFERENCES parcel(parcel_id),
                       elev_m    REAL,      -- ground height, meters above sea level
                       hand_m    REAL,      -- height above the nearest stream, meters
                       relief_m  REAL       -- height minus the average height within 500 m
                   )""")
    if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'staging_terrain'").fetchone():
        con.execute("""INSERT OR REPLACE INTO parcel_terrain
                       SELECT parcel_id, AVG(elev_m), AVG(hand_m), AVG(relief_m) FROM staging_terrain
                       WHERE parcel_id IN (SELECT parcel_id FROM parcel) GROUP BY parcel_id""")
        con.execute("DROP TABLE staging_terrain")
    con.commit()
    n = con.execute("SELECT COUNT(*) FROM parcel_terrain WHERE elev_m IS NOT NULL").fetchone()[0]
    log(f"  properties with ground height: {n:,}")
