import os
import pandas as pd


def setup(tracts, work_crs, log, config, read_layer):
    path = getattr(config, "ZCTA_SHP", None)
    if not path or not os.path.exists(path):
        log("  ZIP areas: file not found, so empty ZIP codes stay empty "
            f"({path or 'set ZCTA_SHP in config.py'})")
        return None
    import pyogrio
    fields = list(pyogrio.read_info(path)["fields"])
    col = next((f for f in fields if f.upper().startswith("ZCTA5CE")), None)
    if not col:
        log(f"  ZIP areas: no ZCTA5CE column in {os.path.basename(path)}; skipped")
        return None
    file_crs = pyogrio.read_info(path)["crs"]
    box = tuple(tracts.to_crs(file_crs).total_bounds)
    z = read_layer(path, [col], bbox=box).to_crs(work_crs)
    z = z.rename(columns={col: "zcta"})[["zcta", "geometry"]]
    log(f"  ZIP areas: {len(z):,}")
    return z


def fill(zcta, out, pts):
    import geopandas as gpd
    if zcta is None:
        return
    missing = out["zip"].isna().to_numpy() if "zip" in out else None
    if missing is None:
        out["zip"] = None
        missing = out["zip"].isna().to_numpy()
    if not missing.any():
        return
    j = gpd.sjoin(pts, zcta, predicate="within", how="left")
    z = j[~j.index.duplicated()].sort_index()["zcta"]
    out["zip"] = out["zip"].where(~pd.Series(missing, index=out.index), pd.Series(z.values, index=out.index))
