-- 03_queries.sql : Flood Risk Database - our 22 questions

-- Q1. For each county, how many parcels are in the high-risk flood zone, and what percent of all parcels is that?
SELECT s.state_name, co.county_name,
       COUNT(*)                                    AS parcels,
       SUM(r.in_sfha)                              AS parcels_high_risk,
       ROUND(100.0 * SUM(r.in_sfha) / COUNT(*), 2) AS pct_high_risk
FROM parcel p
JOIN parcel_risk r ON r.parcel_id = p.parcel_id
JOIN county co  ON co.county_fips = p.county_fips
JOIN state s  ON s.state_fips = co.state_fips
GROUP BY co.county_fips
ORDER BY pct_high_risk DESC;

-- Q2. What are the top 10 Census tracts with the highest percent of parcels in the high-risk flood zone? (tracts with at least 50 parcels)
SELECT t.geoid, t.tract_name, co.county_name,
       COUNT(*) AS parcels, SUM(r.in_sfha) AS parcels_high_risk,
       ROUND(100.0 * SUM(r.in_sfha) / COUNT(*), 1) AS pct_high_risk
FROM census_tract t
JOIN county co  ON co.county_fips = t.county_fips
JOIN parcel p  ON p.tract_geoid = t.geoid
JOIN parcel_risk r ON r.parcel_id = p.parcel_id
GROUP BY t.geoid
HAVING COUNT(*) >= 50
ORDER BY pct_high_risk DESC, t.geoid
LIMIT 10;

-- Q3. For each county, what is the total property value in the high-risk flood zone?
SELECT co.county_name,
       COUNT(*)  AS parcels_high_risk,
       ROUND(SUM(v.total_value) / 1e6, 1) AS value_high_risk_million_usd
FROM county co
JOIN parcel p  ON p.county_fips = co.county_fips
JOIN parcel_risk r ON r.parcel_id = p.parcel_id AND r.in_sfha = 1
LEFT JOIN v_latest_value v ON v.parcel_id = p.parcel_id
GROUP BY co.county_fips
ORDER BY value_high_risk_million_usd DESC;

-- Q4. Which Census tracts have the most residential parcels inside a floodway?
SELECT t.geoid, t.tract_name, COUNT(*) AS residential_in_floodway
FROM parcel p
JOIN parcel_risk r  ON r.parcel_id = p.parcel_id AND r.in_floodway = 1
JOIN v_latest_value v ON v.parcel_id = p.parcel_id
JOIN land_use lu  ON lu.land_use_code = v.land_use_code AND lu.land_use_group = 'Residential'
JOIN census_tract t  ON t.geoid = p.tract_geoid
GROUP BY t.geoid
ORDER BY residential_in_floodway DESC
LIMIT 10;

-- Q5. What are the 10 most valuable parcels inside a floodway, and which Census tract is each one in?
SELECT p.parcel_id, p.address, p.city, v.total_value, lu.land_use_group, t.geoid, t.tract_name
FROM parcel p
JOIN parcel_risk r  ON r.parcel_id = p.parcel_id AND r.in_floodway = 1
JOIN v_latest_value v  ON v.parcel_id = p.parcel_id
LEFT JOIN land_use lu  ON lu.land_use_code = v.land_use_code
LEFT JOIN census_tract t ON t.geoid = p.tract_geoid
WHERE v.total_value IS NOT NULL
ORDER BY v.total_value DESC
LIMIT 10;

-- Q6. In each state, which land use types (residential, commercial, industrial, etc.) have the most parcels in the high-risk flood zone?
SELECT s.state_name, COALESCE(lu.land_use_group, 'Unknown') AS land_use_group, COUNT(*) AS parcels_high_risk
FROM parcel p
JOIN parcel_risk r ON r.parcel_id = p.parcel_id AND r.in_sfha = 1
JOIN county co  ON co.county_fips = p.county_fips
JOIN state s  ON s.state_fips = co.state_fips
LEFT JOIN v_latest_value v ON v.parcel_id = p.parcel_id
LEFT JOIN land_use lu  ON lu.land_use_code = v.land_use_code
GROUP BY s.state_fips, land_use_group
ORDER BY s.state_name, parcels_high_risk DESC;

-- Q7. Which Census tracts have no parcels in any high-risk flood zone?
SELECT t.geoid, t.tract_name, co.county_name, COUNT(p.parcel_id) AS parcels
FROM census_tract t
JOIN county co  ON co.county_fips = t.county_fips
LEFT JOIN parcel p  ON p.tract_geoid = t.geoid
LEFT JOIN parcel_risk r ON r.parcel_id = p.parcel_id
GROUP BY t.geoid
HAVING COUNT(p.parcel_id) > 0 AND COALESCE(SUM(r.in_sfha), 0) = 0
ORDER BY parcels DESC;

-- Q8. In each Census tract, how many parcels span more than one flood zone type?
SELECT p.tract_geoid, t.tract_name, COUNT(*) AS split_parcels
FROM parcel p
JOIN parcel_risk r  ON r.parcel_id = p.parcel_id AND r.n_zone_types > 1
LEFT JOIN census_tract t ON t.geoid = p.tract_geoid
GROUP BY p.tract_geoid
ORDER BY split_parcels DESC;

-- Q9. Compare all counties in the database: percent of parcels in the high-risk flood zone and average property value.
SELECT co.county_name, s.state_name,
       COUNT(*)   AS parcels,
       ROUND(100.0 * SUM(r.in_sfha) / COUNT(*), 2) AS pct_high_risk,
       ROUND(AVG(v.total_value))   AS avg_value
FROM county co
JOIN state s  ON s.state_fips = co.state_fips
JOIN parcel p  ON p.county_fips = co.county_fips
JOIN parcel_risk r ON r.parcel_id = p.parcel_id
LEFT JOIN v_latest_value v ON v.parcel_id = p.parcel_id
GROUP BY co.county_fips
ORDER BY pct_high_risk DESC;

-- Q10. For a user-given [Parcel ID or Address], show its flood zone(s), base flood elevation, and Census tract.
SELECT p.parcel_id, p.address, p.city, p.tract_geoid,
       GROUP_CONCAT(DISTINCT fa.fld_zone) AS flood_zones,
       COALESCE(MAX(fa.static_bfe), b.elev) AS base_flood_elev_ft
FROM parcel p
LEFT JOIN parcel_flood pf ON pf.parcel_id = p.parcel_id
LEFT JOIN flood_area fa   ON fa.fld_ar_id = pf.fld_ar_id
LEFT JOIN bfe_line b  ON b.bfe_ln_id = p.nearest_bfe_ln_id
WHERE p.parcel_id = :text
   OR p.parcel_id LIKE '%-' || :text
   OR p.address LIKE '%' || :text || '%'
GROUP BY p.parcel_id
LIMIT 20;

-- Q11. For a chosen [County] and [Flood Zone Code], list all parcels in that zone and their total value.
SELECT p.parcel_id, p.address, fa.fld_zone, fa.zone_subty,
       ROUND(pf.overlap_percent, 1) AS pct_in_zone, v.total_value
FROM county co
JOIN flood_map m  ON m.county_fips = co.county_fips          
JOIN flood_area fa  ON fa.dfirm_id = m.dfirm_id
JOIN parcel_flood pf  ON pf.fld_ar_id = fa.fld_ar_id
JOIN parcel p  ON p.parcel_id = pf.parcel_id
LEFT JOIN v_latest_value v ON v.parcel_id = p.parcel_id
WHERE co.county_name = :county AND fa.fld_zone = :zone
ORDER BY v.total_value DESC;

-- Q12. For a chosen [Census Tract GEOID], list all parcels with their flood zone and value.
SELECT p.parcel_id, p.address, GROUP_CONCAT(DISTINCT fa.fld_zone) AS flood_zones, v.total_value
FROM parcel p
LEFT JOIN parcel_flood pf  ON pf.parcel_id = p.parcel_id
LEFT JOIN flood_area fa  ON fa.fld_ar_id = pf.fld_ar_id
LEFT JOIN v_latest_value v ON v.parcel_id = p.parcel_id
WHERE p.tract_geoid = :geoid
GROUP BY p.parcel_id
ORDER BY v.total_value DESC;

-- Q13. Find parcels with a value between [Min Value] and [Max Value] that are in the high-risk flood zone in a chosen [County].
SELECT p.parcel_id, p.address, p.city, v.total_value
FROM parcel p
JOIN county co  ON co.county_fips = p.county_fips
JOIN parcel_risk r  ON r.parcel_id = p.parcel_id AND r.in_sfha = 1
JOIN v_latest_value v ON v.parcel_id = p.parcel_id
WHERE co.county_name = :county AND v.total_value BETWEEN :min_value AND :max_value
ORDER BY v.total_value DESC;

-- Q14. For a chosen [State or County], add up the number of parcels and property value in the high-risk flood zone at each level below it (county, tract).
WITH base AS (
    SELECT s.state_name, co.county_name, p.tract_geoid, r.in_sfha, v.total_value
    FROM parcel p
    JOIN parcel_risk r ON r.parcel_id = p.parcel_id
    JOIN county co  ON co.county_fips = p.county_fips
    JOIN state s  ON s.state_fips = co.state_fips
    LEFT JOIN v_latest_value v ON v.parcel_id = p.parcel_id
    WHERE s.state_name = :area OR co.county_name = :area
)
SELECT 1 AS level_no, 'state' AS level, state_name AS area, SUM(in_sfha) AS parcels_high_risk,
       SUM(CASE WHEN in_sfha = 1 THEN total_value END) AS value_high_risk
FROM base GROUP BY state_name
UNION ALL
SELECT 2, 'county', county_name, SUM(in_sfha), SUM(CASE WHEN in_sfha = 1 THEN total_value END)
FROM base GROUP BY county_name
UNION ALL
SELECT 3, 'tract', tract_geoid, SUM(in_sfha), SUM(CASE WHEN in_sfha = 1 THEN total_value END)
FROM base GROUP BY tract_geoid
ORDER BY level_no, parcels_high_risk DESC;

-- Q15. For a chosen [Census Tract GEOID], what percent of its parcels is in a high-risk flood zone?
SELECT t.geoid, t.tract_name,
       COUNT(p.parcel_id) AS parcels,
       COALESCE(SUM(r.in_sfha), 0)  AS parcels_high_risk,
       ROUND(100.0 * SUM(r.in_sfha) / COUNT(p.parcel_id), 1) AS pct_high_risk
FROM census_tract t
LEFT JOIN parcel p  ON p.tract_geoid = t.geoid
LEFT JOIN parcel_risk r ON r.parcel_id = p.parcel_id
WHERE t.geoid = :geoid
GROUP BY t.geoid;

-- Q16. For a chosen [ZIP Code], how many parcels are in a high-risk flood zone, and what is their total value?
SELECT p.zip, COUNT(*) AS parcels_high_risk, SUM(v.total_value) AS total_value_high_risk
FROM parcel p
JOIN parcel_risk r ON r.parcel_id = p.parcel_id AND r.in_sfha = 1
LEFT JOIN parcel_value v ON v.parcel_id = p.parcel_id
     AND v.tax_year = (SELECT MAX(x.tax_year) FROM parcel_value x WHERE x.parcel_id = p.parcel_id)
WHERE p.zip = :zip
GROUP BY p.zip;

-- Q17. For a chosen [Land Use Code] and [Min Acres], list parcels that are not in any high-risk flood zone.
SELECT p.parcel_id, p.address, p.acreage, lu.land_use_name
FROM parcel p
JOIN parcel_value v ON v.parcel_id = p.parcel_id
JOIN land_use lu  ON lu.land_use_code = v.land_use_code
WHERE v.tax_year = (SELECT MAX(x.tax_year) FROM parcel_value x WHERE x.parcel_id = p.parcel_id)
  AND v.land_use_code = :land_use_code
  AND p.acreage >= :min_acres
  AND NOT EXISTS (SELECT 1 FROM parcel_flood pf
                  JOIN flood_area fa ON fa.fld_ar_id = pf.fld_ar_id
                  WHERE pf.parcel_id = p.parcel_id AND fa.sfha_tf = 'T')
ORDER BY p.acreage DESC;

-- Q18. For a chosen [Parcel ID], what percent of the parcel's area falls in each flood zone it overlaps?
SELECT p.parcel_id, p.address, fa.fld_zone, z.description,
       ROUND(SUM(pf.overlap_percent), 1) AS pct_of_parcel
FROM parcel p
JOIN parcel_flood pf   ON pf.parcel_id = p.parcel_id
JOIN flood_area fa  ON fa.fld_ar_id = pf.fld_ar_id
JOIN flood_zone_type z ON z.fld_zone = fa.fld_zone
WHERE p.parcel_id = :parcel_id OR p.parcel_id LIKE '%-' || :parcel_id
GROUP BY p.parcel_id, fa.fld_zone
ORDER BY pct_of_parcel DESC;

-- Q19. Find parcels within [Distance] meters of a given [Latitude, Longitude] that are in a chosen [Flood Zone Code].
SELECT DISTINCT p.parcel_id, p.address, fa.fld_zone,
       ROUND(sqrt(((p.lat - :lat) * 111320) * ((p.lat - :lat) * 111320) + ((p.lon - :lon) * :m_per_deg_lon) * ((p.lon - :lon) * :m_per_deg_lon))) AS distance_m
FROM parcel p
JOIN parcel_flood pf ON pf.parcel_id = p.parcel_id
JOIN flood_area fa  ON fa.fld_ar_id = pf.fld_ar_id
WHERE fa.fld_zone = :zone
  AND ((p.lat - :lat) * 111320) * ((p.lat - :lat) * 111320)
    + ((p.lon - :lon) * :m_per_deg_lon) * ((p.lon - :lon) * :m_per_deg_lon) <= :distance_m * :distance_m
ORDER BY distance_m;

-- Q20. For a chosen [Tax Year], which Census tracts have more than [Min Percent] of their parcel value in a high-risk flood zone?
SELECT t.geoid, t.tract_name,
       SUM(v.total_value)  AS total_value,
       SUM(CASE WHEN r.in_sfha = 1 THEN v.total_value ELSE 0 END) AS value_high_risk,
       ROUND(100.0 * SUM(CASE WHEN r.in_sfha = 1 THEN v.total_value ELSE 0 END)
             / SUM(v.total_value), 1)   AS pct_value_high_risk
FROM census_tract t
JOIN parcel p  ON p.tract_geoid = t.geoid
JOIN parcel_risk r  ON r.parcel_id = p.parcel_id
JOIN parcel_value v ON v.parcel_id = p.parcel_id AND v.tax_year = :tax_year
GROUP BY t.geoid
HAVING SUM(v.total_value) > 0 AND pct_value_high_risk > :min_percent
ORDER BY pct_value_high_risk DESC;

-- Q21. For a typed [Street, town or landmark], which places match, how many properties are there, and what share is in the high-risk flood zone?
SELECT pl.kind, pl.name, pl.city, co.county_name,
       pl.parcels, pl.high_risk,
       ROUND(100.0 * pl.high_risk / pl.parcels, 1) AS pct_high_risk,
       pl.value_at_risk
FROM place pl
JOIN county co ON co.county_fips = pl.county_fips
WHERE pl.name LIKE '%' || :place || '%'
ORDER BY pl.parcels DESC
LIMIT 20;

-- Q22. In each county, how high do properties sit inside and outside the high-risk flood zone (ground height and height above the nearest stream)?
SELECT co.county_name,
       CASE WHEN r.in_sfha = 1 THEN 'In high-risk zone' ELSE 'Outside' END AS fema_area,
       COUNT(*)  AS parcels,
       ROUND(AVG(t.elev_m), 1)  AS avg_ground_height_m,
       ROUND(AVG(t.hand_m), 1)  AS avg_height_above_stream_m,
       ROUND(AVG(t.relief_m), 1) AS avg_height_vs_area_m
FROM parcel p
JOIN parcel_risk r  ON r.parcel_id = p.parcel_id
JOIN parcel_terrain t ON t.parcel_id = p.parcel_id
JOIN county co  ON co.county_fips = p.county_fips
WHERE t.elev_m IS NOT NULL
GROUP BY co.county_name, fema_area
ORDER BY co.county_name, fema_area;
