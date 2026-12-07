DROP TABLE IF EXISTS place_search;
DROP TABLE IF EXISTS place;

CREATE TABLE place (
    place_id   INTEGER PRIMARY KEY,
    kind    TEXT NOT NULL CHECK (kind IN ('street', 'city', 'zip')),
    name    TEXT NOT NULL,           -- street name, city name or ZIP code
    city    TEXT,                    
    county_fips   TEXT NOT NULL REFERENCES county(county_fips),
    parcels    INTEGER NOT NULL,
    high_risk    INTEGER,                 -- properties in the high-risk area (SFHA)
    floodway   INTEGER,
    cls_high   INTEGER,
    cls_moderate  INTEGER,
    cls_low   INTEGER,
    avg_score   REAL,
    value_at_risk REAL,
    total_value  REAL,
    lat REAL, lon REAL, min_lat REAL, min_lon REAL, max_lat REAL, max_lon REAL
);

INSERT INTO place (kind, name, city, county_fips, parcels, high_risk, floodway, cls_high, cls_moderate, cls_low,
                   avg_score, value_at_risk, total_value, lat, lon, min_lat, min_lon, max_lat, max_lon)
SELECT 'street', p.street, p.city, p.county_fips, COUNT(*), SUM(r.in_sfha), SUM(r.in_floodway),
       SUM(r.risk_class = 'High'), SUM(r.risk_class = 'Moderate'), SUM(r.risk_class = 'Low'),
       ROUND(AVG(r.risk_score), 1), SUM(CASE WHEN r.in_sfha = 1 THEN v.total_value END), SUM(v.total_value),
       AVG(p.lat), AVG(p.lon), MIN(p.lat), MIN(p.lon), MAX(p.lat), MAX(p.lon)
FROM parcel p JOIN parcel_risk r ON r.parcel_id = p.parcel_id
LEFT JOIN v_latest_value v ON v.parcel_id = p.parcel_id
WHERE p.street IS NOT NULL
GROUP BY p.county_fips, p.street, p.city;

INSERT INTO place (kind, name, city, county_fips, parcels, high_risk, floodway, cls_high, cls_moderate, cls_low,
                   avg_score, value_at_risk, total_value, lat, lon, min_lat, min_lon, max_lat, max_lon)
SELECT 'city', p.city, NULL, p.county_fips, COUNT(*), SUM(r.in_sfha), SUM(r.in_floodway),
       SUM(r.risk_class = 'High'), SUM(r.risk_class = 'Moderate'), SUM(r.risk_class = 'Low'),
       ROUND(AVG(r.risk_score), 1), SUM(CASE WHEN r.in_sfha = 1 THEN v.total_value END), SUM(v.total_value),
       AVG(p.lat), AVG(p.lon), MIN(p.lat), MIN(p.lon), MAX(p.lat), MAX(p.lon)
FROM parcel p JOIN parcel_risk r ON r.parcel_id = p.parcel_id
LEFT JOIN v_latest_value v ON v.parcel_id = p.parcel_id
WHERE p.city IS NOT NULL AND p.city <> ''
GROUP BY p.county_fips, p.city;

INSERT INTO place (kind, name, city, county_fips, parcels, high_risk, floodway, cls_high, cls_moderate, cls_low,
                   avg_score, value_at_risk, total_value, lat, lon, min_lat, min_lon, max_lat, max_lon)
SELECT 'zip', p.zip, NULL, p.county_fips, COUNT(*), SUM(r.in_sfha), SUM(r.in_floodway),
       SUM(r.risk_class = 'High'), SUM(r.risk_class = 'Moderate'), SUM(r.risk_class = 'Low'),
       ROUND(AVG(r.risk_score), 1), SUM(CASE WHEN r.in_sfha = 1 THEN v.total_value END), SUM(v.total_value),
       AVG(p.lat), AVG(p.lon), MIN(p.lat), MIN(p.lon), MAX(p.lat), MAX(p.lon)
FROM parcel p JOIN parcel_risk r ON r.parcel_id = p.parcel_id
LEFT JOIN v_latest_value v ON v.parcel_id = p.parcel_id
WHERE p.zip IS NOT NULL AND p.zip <> ''
GROUP BY p.county_fips, p.zip
HAVING COUNT(*) >= 5;

CREATE INDEX idx_place_kind ON place(kind, county_fips);

CREATE VIRTUAL TABLE place_search USING fts5(name, city, content='place', content_rowid='place_id', tokenize='unicode61');
INSERT INTO place_search(place_search) VALUES('rebuild');
