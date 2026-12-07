-- 01_schema.sql : Flood Risk Database (Harris, Ashe and Honolulu counties)

CREATE TABLE state (
    state_fips  TEXT PRIMARY KEY CHECK (length(state_fips) = 2),
    state_name  TEXT NOT NULL UNIQUE
);

CREATE TABLE county (
    county_fips TEXT PRIMARY KEY CHECK (length(county_fips) = 5),   
    county_name TEXT NOT NULL,
    state_fips TEXT NOT NULL REFERENCES state(state_fips),
    UNIQUE (county_name, state_fips)
);

CREATE TABLE census_tract (
    geoid  TEXT PRIMARY KEY CHECK (length(geoid) = 11),
    county_fips  TEXT NOT NULL REFERENCES county(county_fips),
    tract_name  TEXT,
    land_area_sqm  REAL CHECK (land_area_sqm >= 0),
    water_area_sqm REAL CHECK (water_area_sqm >= 0),
    center_lat  REAL,
    center_lon  REAL,
    geom_geojson  TEXT                      -- simplified tract outline for the website map (WGS84)
);

CREATE TABLE land_use (
    land_use_code  TEXT PRIMARY KEY,         
    land_use_name  TEXT NOT NULL,
    land_use_group TEXT NOT NULL            
);

CREATE TABLE flood_map (
    dfirm_id  TEXT PRIMARY KEY,           
    county_fips TEXT REFERENCES county(county_fips),
    version_id  TEXT
);

CREATE TABLE flood_zone_type (
    fld_zone  TEXT PRIMARY KEY,            
    description TEXT NOT NULL
);

CREATE TABLE flood_area (
    fld_ar_id  TEXT PRIMARY KEY,
    dfirm_id  TEXT NOT NULL REFERENCES flood_map(dfirm_id),
    fld_zone  TEXT NOT NULL REFERENCES flood_zone_type(fld_zone),
    zone_subty  TEXT,
    sfha_tf  TEXT CHECK (sfha_tf IN ('T', 'F')),        -- T = high-risk (1% annual chance)
    static_bfe  REAL,
    depth  REAL,
    len_unit  TEXT,
    area_sqm  REAL CHECK (area_sqm >= 0),
    geom_geojson TEXT,                       
    min_lon REAL, min_lat REAL,              --   NULL for minimal-hazard areas, which the map does not draw
    max_lon REAL, max_lat REAL,
    is_floodway INTEGER GENERATED ALWAYS AS
        (CASE WHEN zone_subty LIKE '%FLOODWAY%' THEN 1 ELSE 0 END) VIRTUAL
);

CREATE TABLE bfe_line (
    bfe_ln_id TEXT PRIMARY KEY,
    dfirm_id  TEXT NOT NULL REFERENCES flood_map(dfirm_id),
    elev  REAL                           
);

CREATE TABLE parcel (
    parcel_id  TEXT PRIMARY KEY,      
    county_fips  TEXT NOT NULL REFERENCES county(county_fips),
    tract_geoid  TEXT REFERENCES census_tract(geoid),
    address   TEXT,
    city  TEXT,
    zip  TEXT,
    acreage   REAL CHECK (acreage IS NULL OR acreage >= 0),
    year_improved   INTEGER,
    area_sqm   REAL CHECK (area_sqm >= 0),
    lat   REAL,
    lon   REAL,
    flood_depth_ft  REAL,
    dist_to_water_m   REAL CHECK (dist_to_water_m IS NULL OR dist_to_water_m >= 0),
    nearest_bfe_ln_id TEXT REFERENCES bfe_line(bfe_ln_id),
    street  TEXT                   
);

CREATE TABLE parcel_value (
    parcel_id  TEXT NOT NULL REFERENCES parcel(parcel_id),
    tax_year   INTEGER NOT NULL,
    land_value  REAL CHECK (land_value >= 0),
    building_value REAL CHECK (building_value >= 0),
    total_value  REAL CHECK (total_value >= 0),
    land_use_code  TEXT REFERENCES land_use(land_use_code),
    PRIMARY KEY (parcel_id, tax_year)
);

CREATE TABLE parcel_flood (                  
    parcel_id   TEXT NOT NULL REFERENCES parcel(parcel_id),
    fld_ar_id   TEXT NOT NULL REFERENCES flood_area(fld_ar_id),
    overlap_sqm   REAL CHECK (overlap_sqm >= 0),
    overlap_percent REAL CHECK (overlap_percent BETWEEN 0 AND 100),
    PRIMARY KEY (parcel_id, fld_ar_id)
);

CREATE TABLE parcel_risk (                  
    parcel_id  TEXT PRIMARY KEY REFERENCES parcel(parcel_id),
    in_sfha   INTEGER NOT NULL CHECK (in_sfha IN (0, 1)),
    in_floodway   INTEGER NOT NULL CHECK (in_floodway IN (0, 1)),
    in_moderate   INTEGER NOT NULL CHECK (in_moderate IN (0, 1)),
    sfha_overlap_pct REAL CHECK (sfha_overlap_pct BETWEEN 0 AND 100),
    n_zone_types   INTEGER,
    risk_score  REAL CHECK (risk_score BETWEEN 0 AND 100),
    risk_class  TEXT CHECK (risk_class IN ('High', 'Moderate', 'Low')),
    ml_probability  REAL CHECK (ml_probability IS NULL OR ml_probability BETWEEN 0 AND 1)
);

CREATE INDEX idx_tract_county  ON census_tract(county_fips);
CREATE INDEX idx_parcel_tract  ON parcel(tract_geoid);
CREATE INDEX idx_parcel_county ON parcel(county_fips);
CREATE INDEX idx_parcel_zip  ON parcel(zip);
CREATE INDEX idx_parcel_street ON parcel(county_fips, street);   
CREATE INDEX idx_parcel_city   ON parcel(county_fips, city);
CREATE INDEX idx_pf_area   ON parcel_flood(fld_ar_id);
CREATE INDEX idx_fa_zone   ON flood_area(fld_zone);
CREATE INDEX idx_pv_landuse   ON parcel_value(land_use_code);
CREATE INDEX idx_risk_class   ON parcel_risk(risk_class);
CREATE INDEX idx_parcel_latlon ON parcel(lat, lon);          
CREATE INDEX idx_risk_sfha   ON parcel_risk(in_sfha);
CREATE INDEX idx_risk_score   ON parcel_risk(risk_score DESC);     
CREATE INDEX idx_pv_value   ON parcel_value(total_value DESC);     
CREATE INDEX idx_fa_bbox   ON flood_area(min_lon, max_lon);

CREATE VIRTUAL TABLE parcel_search USING fts5(
    address, city, zip, content='parcel', content_rowid='rowid', tokenize='unicode61');

CREATE VIEW v_latest_value AS
SELECT pv.* FROM parcel_value pv
WHERE pv.tax_year = (SELECT MAX(x.tax_year) FROM parcel_value x WHERE x.parcel_id = pv.parcel_id);
