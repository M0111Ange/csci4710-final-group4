import os

# Folders
DATA = os.environ.get("FLOOD_DATA", "/content/drive/MyDrive/CSCI5710/flood_project")
DB_PATH = os.environ.get("FLOOD_DB", "flood_risk.db")
CHUNK_SIZE = 150_000
USE_ELEVATION = True     # ground height from USGS for the model 
ZCTA_SHP = f"{DATA}/tl_2025_us_zcta520.shp"
SFHA_MIN_PCT = 10.0
MIN_OVERLAP_PCT = 1.0

STATES = {"48": "Texas", "37": "North Carolina", "15": "Hawaii"}

# Counties
COUNTIES = [
    dict(
        state_fips="48", county_fips="201", county_name="Harris",
        parcel_shp=f"{DATA}/Harris/Parcels.shp",
        parcel_crs="EPSG:2278",            # used only if the file has no .prj
        parcel_cols=dict(local_id="HCAD_NUM", address="LocAddr", city="city", zip="zip", acreage="Acreage", year_improved="yr_impr"),
        values="appraisal",
        appraisal_file=f"{DATA}/Harris/real_acct.txt",
        appraisal_cols=dict(local_id="acct", tax_year="yr", land_value="land_val", building_value="bld_val", total_value="tot_mkt_val", land_use_code="state_class"),
        appraisal_sep="\t",
        tax_year_default=2025,
        flood_area_shp=f"{DATA}/Harris/S_FLD_HAZ_AR.shp",
        bfe_shp=f"{DATA}/Harris/S_BFE.shp",
        water_line_shp=f"{DATA}/Harris/S_WTR_LN.shp",
        tract_shp=f"{DATA}/Harris/tl_2025_48_tract.shp",
        depth_raster=None,              
    ),

    # Ashe County, North Carolina
    dict(
        state_fips="37", county_fips="009", county_name="Ashe",
        parcel_shp=f"{DATA}/Ashe/Parcels.shp",
        parcel_crs=None,
        parcel_cols=dict(local_id="PARNO", address="SITEADD", city="SCITY", zip="SZIP", acreage="GISACRES", year_improved=None),
        values="parcel",
        value_cols=dict(total_value="PARVAL", land_value="LANDVAL", building_value="IMPROVVAL", land_use_code="PARUSEDESC"),
        tax_year_default=2026,
        flood_area_shp=f"{DATA}/Ashe/S_FLD_HAZ_AR.shp",
        bfe_shp=f"{DATA}/Ashe/S_BFE.shp",
        water_line_shp=f"{DATA}/Ashe/S_WTR_LN.shp",
        tract_shp=f"{DATA}/Ashe/tl_2025_37_tract.shp",
        depth_raster=None,
    ),

    # Honolulu County, Hawaii (Nahian) 
    dict(
        state_fips="15", county_fips="003", county_name="Honolulu",
        parcel_shp=f"{DATA}/Honolulu/Parcels.shp",
        parcel_crs="EPSG:26904", 
        parcel_cols=dict(local_id="tmk", address=None, city=None, zip=None, acreage="gisacres", year_improved=None),
        id_style="hawaii_tmk",             
        values="appraisal",
        appraisal_file=[f"{DATA}/Honolulu/ASMTGIS.csv", f"{DATA}/Honolulu/ASMTPITT.csv"],
        appraisal_sep=",",
        appraisal_cols=dict(local_id="tmk", tax_year="taxyr", land_value="landvalue", building_value="buildingvalue", total_value=None, land_use_code=None, row_id="parid"),
        appraisal_sum=True,                
        tax_year_default=2026,
        flood_area_shp=f"{DATA}/Honolulu/S_FLD_HAZ_AR.shp",
        bfe_shp=f"{DATA}/Honolulu/S_BFE.shp",
        water_line_shp=f"{DATA}/Honolulu/S_WTR_LN.shp",
        tract_shp=f"{DATA}/Honolulu/tl_2025_15_tract.shp",
        # Only Oahu (west, south, east, north)
        area_lonlat=(-158.40, 21.15, -157.55, 21.80),
        depth_raster=None,
    ),
]


# Land use
def texas_land_use(code):
    """Texas state property classes used by HCAD (A1 = single-family home, F1 = commercial, ...)."""
    c = str(code).strip().upper()
    if c.startswith("F2"):
        return "Industrial", "Industrial real property"
    groups = {
        "A": ("Residential", "Single-family residential"), "B": ("Residential", "Multifamily residential"),
        "C": ("Vacant", "Vacant lot or tract"), "D": ("Agricultural", "Qualified agricultural land"),
        "E": ("Agricultural", "Rural land and farm home"), "F": ("Commercial", "Commercial real property"),
        "G": ("Other", "Oil, gas and minerals"), "J": ("Utility", "Utilities"),
        "L": ("Commercial", "Business personal property"), "M": ("Residential", "Mobile home"),
        "O": ("Residential", "Residential inventory"), "X": ("Exempt", "Exempt (government, religious, etc.)"),
    }
    return groups.get(c[:1], ("Other", f"Texas class {c}"))


def keyword_land_use(code):
    """For counties that store a land use description (North Carolina, Hawaii)."""
    c = str(code).strip().upper()
    rules = [("Residential", ("RESID", "SINGLE", "DWELL", "HOUSE", "MOBILE", "CONDO", "APART", "MULTI")),
             ("Commercial", ("COMM", "RETAIL", "OFFICE", "STORE", "HOTEL", "RESTAUR", "BUSINESS")),
             ("Industrial", ("INDUST", "MANUF", "WAREH")),
             ("Agricultural", ("AGRI", "FARM", "FOREST", "TIMBER", "PASTURE", "CROP")),
             ("Vacant", ("VACANT", "UNIMPROVED")),
             ("Exempt", ("EXEMPT", "CHURCH", "SCHOOL", "GOVERN", "PUBLIC", "PARK", "CEMETER")),
             ("Utility", ("UTIL",))]
    for group, words in rules:
        if any(w in c for w in words):
            return group, c.title()[:80]
    return "Other", c.title()[:80] if c else "Unknown"


LAND_USE_RULES = {"48": texas_land_use, "37": keyword_land_use, "15": keyword_land_use}
