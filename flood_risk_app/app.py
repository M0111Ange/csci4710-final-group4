import argparse, gzip, io, json, math, os, re, sqlite3, time, csv
from functools import lru_cache
from flask import Flask, Response, g, jsonify, request, send_from_directory

HERE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder=os.path.join(HERE, "static"), static_url_path="/static")
DB_PATH = os.environ.get("FLOOD_DB", os.path.join(HERE, "flood_risk.db"))


# database
def db():
    if "con" not in g:
        if not os.path.exists(DB_PATH):
            raise FileNotFoundError(f"Database not found: {DB_PATH}. Run build_database.py first.")
        con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, check_same_thread=False)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA mmap_size = 4000000000")      # read the file through memory mapping 
        con.execute("PRAGMA cache_size = -200000")        # 200 MB page cache
        con.create_function("sqrt", 1, lambda x: math.sqrt(x) if x is not None and x >= 0 else None)
        g.con = con
    return g.con


@app.teardown_appcontext
def close_db(_):
    con = g.pop("con", None)
    if con is not None:
        con.close()


def rows(sql, params=()):
    return [dict(r) for r in db().execute(sql, params).fetchall()]


def one(sql, params=()):
    r = db().execute(sql, params).fetchone()
    return dict(r) if r else None


@app.errorhandler(Exception)
def on_error(e):
    code = getattr(e, "code", 500)
    if not isinstance(code, int):
        code = 500
    return jsonify(error=str(e)), code


@app.after_request
def compress(resp):
    if (resp.status_code == 200 and not resp.direct_passthrough
            and "gzip" in request.headers.get("Accept-Encoding", "")
            and resp.mimetype in ("application/json", "text/csv", "application/geo+json")
            and resp.content_length and resp.content_length > 20_000):
        resp.set_data(gzip.compress(resp.get_data(), compresslevel=5))
        resp.headers["Content-Encoding"] = "gzip"
        resp.headers["Content-Length"] = len(resp.get_data())
    return resp


def meta_file():
    p = os.path.splitext(DB_PATH)[0] + "_meta.json"
    if os.path.exists(p):
        with open(p) as f:
            return json.load(f)
    return {}


# pages
@app.route("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/api/meta")
def api_meta():
    return jsonify(_meta())


@lru_cache(maxsize=1)
def _meta():
    counties = rows("""
        SELECT c.county_fips AS fips, c.county_name AS name, s.state_name AS state,
               COUNT(p.parcel_id) AS parcels,
               AVG(p.lat) AS lat, AVG(p.lon) AS lon,
               MIN(p.lat) AS min_lat, MAX(p.lat) AS max_lat, MIN(p.lon) AS min_lon, MAX(p.lon) AS max_lon
        FROM county c JOIN state s ON s.state_fips = c.state_fips
                LEFT JOIN parcel p ON p.county_fips = c.county_fips
                          AND p.tract_geoid IS NOT NULL
                          AND p.lat BETWEEN -90 AND 90 AND p.lat <> 0
        GROUP BY c.county_fips ORDER BY parcels DESC""")
    for c in counties:
        c["parcels"] = one("SELECT COUNT(*) AS n FROM parcel WHERE county_fips = ?", (c["fips"],))["n"]
    for c in counties:
        c["has_values"] = bool(one("""SELECT 1 AS x FROM parcel_value v JOIN parcel p ON p.parcel_id = v.parcel_id
                                       WHERE p.county_fips = ? LIMIT 1""", (c["fips"],)))
    m = meta_file()
    return {"counties": counties, "built": m.get("built"), "model": m.get("model", {}),
            "sfha_min_pct": m.get("sfha_min_pct", 10),
            "land_use_groups": [r["g"] for r in rows("SELECT DISTINCT land_use_group AS g FROM land_use ORDER BY g")],
            "zones": rows("""SELECT z.fld_zone AS code, z.description FROM flood_zone_type z
                             WHERE EXISTS (SELECT 1 FROM flood_area f WHERE f.fld_zone = z.fld_zone)
                             ORDER BY z.fld_zone""")}


# search
ABBR = {"street": "st", "avenue": "ave", "boulevard": "blvd", "drive": "dr", "road": "rd", "lane": "ln",
        "court": "ct", "place": "pl", "parkway": "pkwy", "highway": "hwy", "circle": "cir", "terrace": "ter",
        "trail": "trl", "freeway": "fwy", "expressway": "expy", "square": "sq", "north": "n", "south": "s",
        "east": "e", "west": "w", "mount": "mt", "saint": "st", "fort": "ft"}


def fts_query(text, short_forms=False):
    words = re.findall(r"[A-Za-z0-9]+", text)
    if short_forms:
        words = [ABBR.get(w.lower(), w) for w in words]
    return " ".join(f'"{w}"*' for w in words[:8])


PLACE_COLS = """pl.place_id, pl.kind, pl.name, pl.city, pl.county_fips, pl.parcels, pl.high_risk, pl.floodway,
pl.cls_high, pl.cls_moderate, pl.cls_low, pl.avg_score, pl.value_at_risk, pl.total_value,
pl.lat, pl.lon, pl.min_lat, pl.min_lon, pl.max_lat, pl.max_lon,
co.county_name, s.state_name"""


@lru_cache(maxsize=1)
def has_places():
    return bool(one("SELECT 1 AS x FROM sqlite_master WHERE name = 'place_search'"))


def search_places(q, limit=6):
    if not has_places():
        return []
    m = fts_query(q, short_forms=True)
    if not m:
        return []
    found = {}
    for query in (f"name : ({m})", f"name : ({fts_query(q)})", m):
        if found:
            break
        for r in rows(f"""SELECT {PLACE_COLS} FROM place_search x
                          JOIN place pl  ON pl.place_id = x.rowid
                          JOIN county co ON co.county_fips = pl.county_fips
                          JOIN state s   ON s.state_fips = co.state_fips
                          WHERE place_search MATCH ?
                          ORDER BY length(pl.name), pl.parcels DESC LIMIT 20""", (query,)):
            found.setdefault(r["place_id"], r)
    return list(found.values())[:limit]


@app.route("/api/search")
def api_search():
    q = request.args.get("q", "").strip()
    if len(q) < 2:
        return jsonify(places=[], parcels=[])
    out, seen = [], set()
    compact = re.sub(r"\s+", "", q)
    for c in _meta()["counties"]:
        for r in rows("""SELECT p.parcel_id, p.address, p.city, p.zip, co.county_name FROM parcel p
                         JOIN county co ON co.county_fips = p.county_fips WHERE p.parcel_id = ?""",
                      (f"{c['fips']}-{compact}",)):
            out.append(r); seen.add(r["parcel_id"])
    places = [] if re.match(r"^\d+\s+\S", q) or out else search_places(q)
    m = fts_query(q, short_forms=True)
    if m:
        for r in rows("""SELECT p.parcel_id, p.address, p.city, p.zip, co.county_name
                         FROM parcel_search s
                         JOIN parcel p  ON p.rowid = s.rowid
                         JOIN county co ON co.county_fips = p.county_fips
                         WHERE parcel_search MATCH ? LIMIT 8""", (m,)):
            if r["parcel_id"] not in seen:
                out.append(r); seen.add(r["parcel_id"])
    return jsonify(places=places, parcels=out[:8])


def get_place(place_id):
    if not has_places():
        return None
    try:
        place_id = int(place_id)
    except (TypeError, ValueError):
        return None
    return one(f"""SELECT {PLACE_COLS} FROM place pl
                   JOIN county co ON co.county_fips = pl.county_fips
                   JOIN state s   ON s.state_fips = co.state_fips WHERE pl.place_id = ?""", (place_id,))


def place_where(pl):
    x = "+" if pl["parcels"] > 50_000 else ""
    if pl["kind"] == "street":
        return f"{x}p.county_fips = ? AND {x}p.street = ? AND p.city IS ?", [pl["county_fips"], pl["name"], pl["city"]]
    if pl["kind"] == "city":
        return f"{x}p.county_fips = ? AND {x}p.city = ?", [pl["county_fips"], pl["name"]]
    return f"{x}p.county_fips = ? AND {x}p.zip = ?", [pl["county_fips"], pl["name"]]


@app.route("/api/place/<int:place_id>")
def api_place(place_id):
    pl = get_place(place_id)
    if not pl:
        return jsonify(error="That place is not in the database."), 404
    w, prm = place_where(pl)
    pl["county_pct"] = county_summary(pl["county_fips"])["pct_high_risk"]
    pl["has_values"] = next((c["has_values"] for c in _meta()["counties"] if c["fips"] == pl["county_fips"]), False)
    pl["riskiest"] = rows(f"SELECT {LIST_COLS} {FROM_SQL} WHERE {w} ORDER BY r.risk_score DESC LIMIT 8", prm)
    pl["zones"] = rows(f"""SELECT fa.fld_zone AS zone, COUNT(DISTINCT pf.parcel_id) AS parcels
                           FROM parcel p JOIN parcel_flood pf ON pf.parcel_id = p.parcel_id
                           JOIN flood_area fa ON fa.fld_ar_id = pf.fld_ar_id
                           WHERE {w} GROUP BY fa.fld_zone ORDER BY parcels DESC""", prm) \
        if pl["parcels"] <= 60_000 else []
    return jsonify(pl)


@app.route("/api/examples")
def api_examples():
    out = {}
    for cls in ("High", "Moderate", "Low"):
        r = one("""SELECT p.parcel_id, p.address FROM parcel_risk r JOIN parcel p ON p.parcel_id = r.parcel_id
                   WHERE r.risk_class = ? AND p.address IS NOT NULL
                   AND r.rowid >= (SELECT MAX(rowid) FROM parcel_risk) / 3 LIMIT 1""", (cls,)) \
            or one("""SELECT p.parcel_id, p.address FROM parcel_risk r JOIN parcel p ON p.parcel_id = r.parcel_id
                      WHERE r.risk_class = ? LIMIT 1""", (cls,))
        if r:
            out[cls] = r
    return jsonify(out)


# one parcel
@app.route("/api/parcel/<path:pid>")
def api_parcel(pid):
    p = one("""
        SELECT p.*, co.county_name, s.state_name, t.tract_name,
               r.in_sfha, r.in_floodway, r.in_moderate, r.sfha_overlap_pct, r.n_zone_types,
               r.risk_score, r.risk_class, r.ml_probability,
               v.tax_year, v.land_value, v.building_value, v.total_value, v.land_use_code,
               lu.land_use_name, lu.land_use_group, b.elev AS nearest_bfe_ft
        FROM parcel p
        JOIN county co  ON co.county_fips = p.county_fips
        JOIN state s  ON s.state_fips = co.state_fips
        LEFT JOIN census_tract t   ON t.geoid = p.tract_geoid
        LEFT JOIN parcel_risk r  ON r.parcel_id = p.parcel_id
        LEFT JOIN v_latest_value v ON v.parcel_id = p.parcel_id
        LEFT JOIN land_use lu  ON lu.land_use_code = v.land_use_code
        LEFT JOIN bfe_line b  ON b.bfe_ln_id = p.nearest_bfe_ln_id
        WHERE p.parcel_id = ?""", (pid,))
    if not p:
        return jsonify(error="No property with that ID."), 404
    p["zones"] = rows("""
        SELECT fa.fld_zone, fa.zone_subty, fa.sfha_tf, fa.is_floodway, fa.static_bfe, z.description,
               ROUND(SUM(pf.overlap_percent), 1) AS pct
        FROM parcel_flood pf
        JOIN flood_area fa ON fa.fld_ar_id = pf.fld_ar_id
        LEFT JOIN flood_zone_type z ON z.fld_zone = fa.fld_zone
        WHERE pf.parcel_id = ?
        GROUP BY fa.fld_zone, fa.zone_subty ORDER BY pct DESC""", (pid,))
    if p["tract_geoid"]:
        p["tract_stats"] = one("""SELECT COUNT(*) AS parcels, SUM(r.in_sfha) AS high_risk,
                                         ROUND(100.0 * SUM(r.in_sfha) / COUNT(*), 1) AS pct
                                  FROM parcel x JOIN parcel_risk r ON r.parcel_id = x.parcel_id
                                  WHERE x.tract_geoid = ?""", (p["tract_geoid"],))
    p["county_pct"] = county_summary(p["county_fips"])["pct_high_risk"]
    return jsonify(p)


# county overview
@lru_cache(maxsize=16)
def county_summary(fips):
    s = one("""
        SELECT COUNT(*) AS parcels, SUM(r.in_sfha) AS high_risk, SUM(r.in_floodway) AS floodway,
               SUM(r.risk_class = 'High') AS cls_high, SUM(r.risk_class = 'Moderate') AS cls_moderate,
               SUM(r.risk_class = 'Low') AS cls_low,
               ROUND(100.0 * SUM(r.in_sfha) / COUNT(*), 2) AS pct_high_risk,
               SUM(CASE WHEN r.in_sfha = 1 THEN v.total_value END) AS value_at_risk,
               SUM(v.total_value) AS total_value
        FROM parcel p JOIN parcel_risk r ON r.parcel_id = p.parcel_id
        LEFT JOIN v_latest_value v ON v.parcel_id = p.parcel_id
        WHERE p.county_fips = ?""", (fips,)) or {}
    s["by_land_use"] = rows("""
        SELECT COALESCE(lu.land_use_group, 'Unknown') AS grp, COUNT(*) AS parcels, SUM(r.in_sfha) AS high_risk
        FROM parcel p JOIN parcel_risk r ON r.parcel_id = p.parcel_id
        LEFT JOIN v_latest_value v ON v.parcel_id = p.parcel_id
        LEFT JOIN land_use lu ON lu.land_use_code = v.land_use_code
        WHERE p.county_fips = ? GROUP BY grp ORDER BY high_risk DESC""", (fips,))
    s["top_tracts"] = rows("""
        SELECT t.geoid, t.tract_name, COUNT(*) AS parcels, SUM(r.in_sfha) AS high_risk,
               ROUND(100.0 * SUM(r.in_sfha) / COUNT(*), 1) AS pct, t.center_lat AS lat, t.center_lon AS lon
        FROM census_tract t JOIN parcel p ON p.tract_geoid = t.geoid
        JOIN parcel_risk r ON r.parcel_id = p.parcel_id
        WHERE t.county_fips = ? GROUP BY t.geoid HAVING COUNT(*) >= 50
        ORDER BY pct DESC, high_risk DESC LIMIT 10""", (fips,))
    s["zones"] = rows("""
        SELECT fa.fld_zone AS zone, COUNT(DISTINCT pf.parcel_id) AS parcels
        FROM parcel_flood pf JOIN flood_area fa ON fa.fld_ar_id = pf.fld_ar_id
        JOIN parcel p ON p.parcel_id = pf.parcel_id
        WHERE p.county_fips = ? GROUP BY fa.fld_zone ORDER BY parcels DESC""", (fips,))
    return s


@app.route("/api/county/<fips>/summary")
def api_county_summary(fips):
    return jsonify(county_summary(fips))


@lru_cache(maxsize=16)
def tract_geojson(fips):
    stats = {r["geoid"]: r for r in rows("""
        SELECT p.tract_geoid AS geoid, COUNT(*) AS parcels, SUM(r.in_sfha) AS high_risk,
               SUM(CASE WHEN r.in_sfha = 1 THEN v.total_value END) AS value_at_risk
        FROM parcel p JOIN parcel_risk r ON r.parcel_id = p.parcel_id
        LEFT JOIN v_latest_value v ON v.parcel_id = p.parcel_id
        WHERE p.county_fips = ? AND p.tract_geoid IS NOT NULL GROUP BY p.tract_geoid""", (fips,))}
    feats = []
    for t in rows("SELECT geoid, tract_name, geom_geojson FROM census_tract WHERE county_fips = ? "
                  "AND geom_geojson IS NOT NULL", (fips,)):
        st = stats.get(t["geoid"], {})
        n = st.get("parcels") or 0
        props = {"geoid": t["geoid"], "name": t["tract_name"], "parcels": n, "high_risk": st.get("high_risk") or 0,
                 "pct": round(100.0 * (st.get("high_risk") or 0) / n, 1) if n else None,
                 "value_at_risk": st.get("value_at_risk")}
        feats.append('{"type":"Feature","properties":%s,"geometry":%s}' % (json.dumps(props), t["geom_geojson"]))
    return '{"type":"FeatureCollection","features":[' + ",".join(feats) + "]}"


@app.route("/api/county/<fips>/tracts")
def api_tracts(fips):
    return Response(tract_geojson(fips), mimetype="application/json")


def bbox_arg():
    try:
        b = [float(x) for x in request.args.get("bbox", "").split(",")]
        return b if len(b) == 4 else None
    except ValueError:
        return None


@app.route("/api/floodzones")
def api_floodzones():
    b = bbox_arg()
    if not b:
        return jsonify(error="bbox=minlon,minlat,maxlon,maxlat is required"), 400
    feats = []
    for r in db().execute("""
            SELECT fld_ar_id, fld_zone, zone_subty, sfha_tf, is_floodway, static_bfe, geom_geojson
            FROM flood_area
            WHERE geom_geojson IS NOT NULL AND max_lon >= ? AND min_lon <= ? AND max_lat >= ? AND min_lat <= ?
            ORDER BY area_sqm DESC LIMIT 2500""", (b[0], b[2], b[1], b[3])):
        props = {"id": r["fld_ar_id"], "zone": r["fld_zone"], "subtype": r["zone_subty"],
                 "high_risk": r["sfha_tf"] == "T", "floodway": bool(r["is_floodway"]), "bfe": r["static_bfe"]}
        feats.append('{"type":"Feature","properties":%s,"geometry":%s}' % (json.dumps(props), r["geom_geojson"]))
    return Response('{"type":"FeatureCollection","features":[' + ",".join(feats) + "]}",
                    mimetype="application/json")


# property search (filters)
SORTS = {"risk": "r.risk_score DESC", "value": "v.total_value DESC", "value_asc": "v.total_value IS NULL, v.total_value ASC", 
         "address": "p.address IS NULL, p.address ASC", "acres": "p.acreage DESC"}


def filter_sql(for_page=False):
    a = request.args
    where, params = ["1 = 1"], []
    if a.get("place"):
        pl = get_place(a["place"])
        if pl:
            w, prm = place_where(pl)
            where.append(w); params += prm
    if a.get("county"):
        where.append("+p.county_fips = ?")
        params.append(a["county"])
    if a.get("zip"):
        where.append("p.zip = ?"); params.append(a["zip"].strip())
    if a.get("tract"):
        where.append("p.tract_geoid = ?"); params.append(a["tract"].strip())
    risks = [x for x in a.get("risk", "").split(",") if x in ("High", "Moderate", "Low")]
    if risks:
        where.append(f"r.risk_class IN ({','.join('?' * len(risks))})"); params += risks
    if a.get("in_sfha") == "1":
        where.append("r.in_sfha = 1")
    if a.get("floodway") == "1":
        where.append("r.in_floodway = 1")
    if a.get("zone"):
        where.append("""EXISTS (SELECT 1 FROM parcel_flood pf JOIN flood_area fa ON fa.fld_ar_id = pf.fld_ar_id
                               WHERE pf.parcel_id = p.parcel_id AND fa.fld_zone = ?)"""); params.append(a["zone"])
    if a.get("land_use"):
        where.append("lu.land_use_group = ?"); params.append(a["land_use"])
    for key, col, op in (("min_value", "+v.total_value", ">="), ("max_value", "+v.total_value", "<="),
                         ("min_acres", "p.acreage", ">=")):
        if a.get(key):
            try:
                params.append(float(a[key])); where.append(f"{col} {op} ?")
            except ValueError:
                pass
    b = bbox_arg()
    if b:
        where.append("p.lat BETWEEN ? AND ? AND p.lon BETWEEN ? AND ?"); params += [b[1], b[3], b[0], b[2]]
    return " AND ".join(where), params


FROM_SQL = """FROM parcel p
JOIN parcel_risk r  ON r.parcel_id = p.parcel_id
LEFT JOIN v_latest_value v ON v.parcel_id = p.parcel_id
LEFT JOIN land_use lu  ON lu.land_use_code = v.land_use_code"""

LIST_COLS = """p.parcel_id, p.address, p.city, p.zip,
(SELECT county_name FROM county c WHERE c.county_fips = p.county_fips) AS county_name, p.tract_geoid, p.acreage, p.lat, p.lon,
r.risk_class, r.risk_score, r.in_sfha, r.in_floodway, ROUND(r.sfha_overlap_pct, 1) AS sfha_pct,
v.total_value, lu.land_use_group,
(SELECT GROUP_CONCAT(DISTINCT fa.fld_zone) FROM parcel_flood pf JOIN flood_area fa ON fa.fld_ar_id = pf.fld_ar_id
  WHERE pf.parcel_id = p.parcel_id) AS zones"""


@app.route("/api/parcels")
def api_parcels():
    where, params = filter_sql()
    page = max(1, int(request.args.get("page", 1)))
    size = min(200, max(10, int(request.args.get("page_size", 50))))
    order = SORTS.get(request.args.get("sort", "risk"), SORTS["risk"])
    t0 = time.time()
    only_county = set(k for k, v in request.args.items() if v) <= {"county", "sort", "page", "page_size"}
    only_place = set(k for k, v in request.args.items() if v) <= {"place", "sort", "page", "page_size"}
    pl = get_place(request.args.get("place")) if only_place and request.args.get("place") else None
    if pl:
        total, agg = pl["parcels"], {"high_risk": pl["high_risk"], "total_value": pl["total_value"]}   
    elif only_county and request.args.get("county"):
        s = county_summary(request.args["county"])         
        total, agg = s["parcels"], {"high_risk": s["high_risk"], "total_value": s["total_value"]}
    else:
        agg = one(f"""SELECT COUNT(*) AS n, SUM(r.in_sfha) AS high_risk, SUM(v.total_value) AS total_value
                      {FROM_SQL} WHERE {where}""", params)
        total = agg.pop("n")
    pwhere, pparams = filter_sql(for_page=True)
    data = rows(f"SELECT {LIST_COLS} {FROM_SQL} WHERE {pwhere} ORDER BY {order} LIMIT ? OFFSET ?",
                pparams + [size, (page - 1) * size])
    return jsonify(total=total, page=page, page_size=size, rows=data, summary=agg,
                   seconds=round(time.time() - t0, 2))


@app.route("/api/parcels.csv")
def api_parcels_csv():
    where, params = filter_sql(for_page=True)
    order = SORTS.get(request.args.get("sort", "risk"), SORTS["risk"])
    cur = db().execute(f"SELECT {LIST_COLS} {FROM_SQL} WHERE {where} ORDER BY {order} LIMIT 100000", params)
    cols = [d[0] for d in cur.description]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    w.writerows(cur.fetchall())
    return Response(buf.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=flood_risk_properties.csv"})


@app.route("/api/points")
def api_points():
    if not bbox_arg() and not request.args.get("place"):
        return jsonify([])
    where, params = filter_sql()
    return jsonify(rows(f"""SELECT p.parcel_id, p.lat, p.lon, p.address, r.risk_class {FROM_SQL} WHERE {where} LIMIT 4000""", params))


@lru_cache(maxsize=16)
def county_zips(fips):
    return [r["zip"] for r in rows("SELECT zip, COUNT(*) AS n FROM parcel WHERE county_fips = ? AND zip IS NOT NULL "
                                   "GROUP BY zip HAVING n >= 5 ORDER BY zip", (fips,))]


@app.route("/api/zips")
def api_zips():
    return jsonify(county_zips(request.args.get("county", "")))


# the 20 report questions
LABELS = {"text": "Parcel ID or address", "parcel_id": "Parcel ID", "county": "County", "zone": "Flood zone code",
          "geoid": "Census tract GEOID", "min_value": "Minimum value ($)", "max_value": "Maximum value ($)",
          "area": "State or county name", "zip": "ZIP code", "land_use_code": "Land use code",
          "min_acres": "Minimum acres", "lat": "Latitude", "lon": "Longitude", "distance_m": "Distance (meters)",
          "tax_year": "Tax year", "min_percent": "Minimum percent",
          "place": "Street, town or landmark"}


@lru_cache(maxsize=1)
def questions():
    text = open(os.path.join(HERE, "sql", "03_queries.sql")).read()
    parts = re.split(r"^-- (Q\d+)\. (.*)\n", text, flags=re.M)
    out = []
    for i in range(1, len(parts), 3):
        qid, title, body = parts[i], parts[i + 1].strip(), parts[i + 2]
        body = re.split(r"^-- =+", body, flags=re.M)[0]
        sql = "\n".join(l for l in body.splitlines() if not l.startswith("--")).strip().rstrip(";")
        names = list(dict.fromkeys(re.findall(r":(\w+)", sql)))
        out.append({"id": qid, "title": title, "sql": sql, "params": [n for n in names if n != "m_per_deg_lon"]})
    return out


@lru_cache(maxsize=1)
def question_defaults():
    d = {}
    ex = one("""SELECT p.parcel_id, p.address, p.tract_geoid, p.lat, p.lon, p.zip, co.county_name, s.state_name
                FROM parcel_risk r JOIN parcel p ON p.parcel_id = r.parcel_id
                JOIN county co ON co.county_fips = p.county_fips JOIN state s ON s.state_fips = co.state_fips
                WHERE r.in_sfha = 1 AND r.n_zone_types > 1 AND p.tract_geoid IS NOT NULL
                  AND p.county_fips = ? LIMIT 1""", (_meta()["counties"][0]["fips"],)) or {}
    local = ex.get("parcel_id", "").split("-", 1)[-1]
    lu = one("SELECT land_use_code FROM parcel_value GROUP BY land_use_code ORDER BY COUNT(*) DESC LIMIT 1")
    ty = one("SELECT MAX(tax_year) AS y FROM parcel_value")
    d.update(text=local, parcel_id=local, county=ex.get("county_name", ""), zone="AE", geoid=ex.get("tract_geoid", ""),
             min_value=200000, max_value=500000, area=ex.get("state_name", ""), zip=ex.get("zip", ""),
             land_use_code=(lu or {}).get("land_use_code") or "A1", min_acres=1,
             lat=round(ex.get("lat") or 0, 5), lon=round(ex.get("lon") or 0, 5), distance_m=500,
             tax_year=(ty or {}).get("y") or 2025, min_percent=20)
    try:  
        st = one("SELECT name FROM place WHERE kind = 'street' ORDER BY parcels DESC LIMIT 1")
        d["place"] = (st or {}).get("name", "MAIN").split(" ")[0].title()
    except sqlite3.Error:
        d["place"] = "Main"
    return d


@app.route("/api/questions")
def api_questions():
    d = question_defaults()
    return jsonify([{"id": q["id"], "title": q["title"], "sql": q["sql"],
                     "params": [{"name": n, "label": LABELS.get(n, n), "default": d.get(n, "")} for n in q["params"]]}
                    for q in questions()])


@app.route("/api/questions/<qid>", methods=["POST"])
def api_run_question(qid):
    q = next((x for x in questions() if x["id"] == qid), None)
    if not q:
        return jsonify(error="Unknown question"), 404
    given = request.get_json(silent=True) or {}
    params = {}
    for n in q["params"]:
        v = given.get(n, "")
        if n in ("min_value", "max_value", "min_acres", "lat", "lon", "distance_m", "min_percent"):
            v = float(v)
        elif n == "tax_year":
            v = int(v)
        params[n] = v
    if "m_per_deg_lon" in q["sql"]:
        params["m_per_deg_lon"] = 111320 * math.cos(math.radians(float(params.get("lat", 0))))
    t0 = time.time()
    cur = db().execute(q["sql"], params)
    cols = [c[0] for c in cur.description]
    data = cur.fetchmany(501)
    return jsonify(columns=cols, rows=[list(r) for r in data[:500]], truncated=len(data) > 500,
                   seconds=round(time.time() - t0, 2))


def warm_up():
    import threading

    def work():
        with app.app_context():
            t0 = time.time()
            for c in _meta()["counties"]:
                county_summary(c["fips"]); tract_geojson(c["fips"]); county_zips(c["fips"])
            questions(); question_defaults()
            print(f"County totals ready ({time.time() - t0:,.0f} s).", flush=True)
    threading.Thread(target=work, daemon=True).start()


def main():
    global DB_PATH
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))
    ap.add_argument("--host", default="0.0.0.0")
    a = ap.parse_args()
    DB_PATH = os.path.abspath(a.db)
    if not os.path.exists(DB_PATH):
        raise SystemExit(f"Database not found: {DB_PATH}\nRun  python build_database.py  first, "
                         "or pass --db /path/to/flood_risk.db")
    warm_up()
    print(f"Flood Risk Lookup is running. Open http://localhost:{a.port} in your browser. (Ctrl+C to stop)")
    app.run(host=a.host, port=a.port, threaded=True, debug=False)


if __name__ == "__main__":
    main()
