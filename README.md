# A Database for Climatic and Geographic Risk

**Group 4:** Nahian Tasnim, Ange Mukundente · **Instructor:** Ryan Johnson  
CSCI 5710 Databases · Saint Louis University · Fall 2026

## Overview

A relational database that scores the flood risk of **1,735,052 properties** in three U.S. counties:
Harris County (Texas), Ashe County (North Carolina) and Honolulu County (Hawaii). It combines FEMA flood
maps, county property records and U.S. Census tracts in one SQLite database. **Flood Risk Lookup** is
our website for searching it.

**Features**

- A flood risk score and class (High, Moderate, Low) for every property
- Property value at risk by county, Census tract and ZIP code
- 22 SQL questions (10 static, 12 dynamic) in `sql/03_queries.sql`
- A machine learning model that predicts high-risk properties without using the FEMA map
- The **Flood Risk Lookup** website, where you can:
  - search by street, town, landmark, ZIP code or address
  - see a risk map with FEMA flood zones
  - filter properties and download them as CSV
  - view county overviews
  - run the 22 questions with no code

## Scope

We built the database for three counties: Harris County, Texas, as the proof of concept, then Ashe County,
North Carolina, and Honolulu County, Hawaii (Oahu), and added a prediction model and the Flood Risk Lookup website.

## Data sources

- **FEMA National Flood Hazard Layer (NFHL):** flood zones, base flood elevations, streams ([FEMA Map Service Center](https://msc.fema.gov/portal/advanceSearch))
- **County parcels and values:**
  - Harris: [HCAD](https://hcad.org/hcad-online-services/pdata/)
  - Ashe: [NC OneMap](https://www.nconemap.gov/)
  - Honolulu: City and County of Honolulu (HOLIS)
- **Census tracts and ZIP code areas:** [U.S. Census Bureau TIGER/Line 2025](https://www2.census.gov/geo/tiger/TIGER2025/)
- **Ground elevation:** [USGS 3D Elevation Program](https://www.usgs.gov/3d-elevation-program)
- **Place names:** [USGS GNIS](https://www.usgs.gov/us-board-on-geographic-names/download-gnis-data)

---

## Tech stack

| | |
|---|---|
| Database | SQLite (with FTS5 full-text search) |
| Data processing | Python, pandas, GeoPandas, Shapely, rasterio |
| Model | scikit-learn (gradient boosting) |
| Website | Flask, HTML, CSS, JavaScript, Leaflet |
| Runs on | Google Colab or any computer with Python 3.10+ |

---

## Repository structure

The repository has **8 branches**:

| Branch | Contents |
|---|---|
| **main** | **The complete, fully working project. Use this branch to reproduce the website.** |
| sql | Schema and queries |
| data | Data files |
| data-pipeline | Database build scripts |
| model | Prediction model |
| website | Flask server and web page |
| notebook | Colab notebook |
| docs | README and diagrams |

Structure of `main`:

```
.
├── README.md                    this file
├── .gitignore                   files Git skips (Python cache, editor files)
├── .gitattributes               stores large data files with Git LFS
├── docs/
│   └── er_diagram.png           ER diagram
├── flood_risk_app/              code
│   ├── run_in_colab.ipynb       builds the database and starts the website in Colab
│   ├── build_database.py        builds the SQLite database from the data files
│   ├── config.py                data paths and settings
│   ├── terrain.py               ground elevation (USGS)
│   ├── zipfill.py               fills missing ZIP codes (Census)
│   ├── landmarks.py             named places for search (USGS GNIS)
│   ├── app.py                   website server (Flask)
│   ├── requirements.txt         Python packages
│   ├── sql/
│   │   ├── 01_schema.sql        tables, keys and types
│   │   ├── 03_queries.sql       the 22 questions
│   │   └── 04_places.sql        search table
│   └── static/
│       ├── index.html           web page
│       ├── app.css              styles
│       └── app.js               page logic
└── flood_project/               data
    ├── Harris/                  HCAD parcels and values, FEMA flood map, Texas Census tracts
    ├── Ashe/                    NC OneMap parcels, FEMA flood map, North Carolina Census tracts
    ├── Honolulu/                Oahu parcels and values, FEMA flood map, Hawaii Census tracts
    ├── tl_2025_us_zcta520.*     Census ZIP code areas
    └── DomesticNames_*.txt      USGS place names
```

---

## How to reproduce

### Option 1: Google Colab

1. On this repository's page, make sure the branch is **`main`**. Then click **Code → Download ZIP** and unzip it.
2. Upload the `flood_risk_app` and `flood_project` folders to your Google Drive, in `MyDrive/CSCI5710/`.
3. Open `flood_risk_app/run_in_colab.ipynb` in Google Colab.
4. Run the cells **one by one, from cell 1 to cell 7** (click ▶ on each cell). Allow access to your Google Drive when asked.

   | Cell | What it does |
   |---|---|
   | 1 | Sets the folder paths and connects Google Drive |
   | 2 | Installs the Python packages |
   | 3 | Copies the app into Colab |
   | 4 | Builds the database, or reuses the one saved on Drive |
   | 5 | Shows the model scores |
   | 6 | Starts the website |
   | 7 | Gives the website link (`https://….trycloudflare.com`) |
   | 8 | Stops the website |

5. Click the link printed under **cell 7** to open the website. It works in any browser and on your phone.
   (Cell 6 also shows a link, but browser protections often block it.)
6. Run cell **8** only when you are done.

Do not use **Runtime → Run all**: it also runs cell 8, which stops the website right after it starts.

The first run builds the database. Harris County alone takes about 20–40 minutes, and all three counties take
longer. The database is saved to Drive, so later runs start the website in about a minute.

### Option 2: Your own computer

Requires Python 3.10 or newer.

```bash
git clone -b main <repository-url>
cd <repository-name>/flood_risk_app
pip install -r requirements.txt

# Mac / Linux
export FLOOD_DATA=../flood_project
# Windows
set FLOOD_DATA=..\flood_project

python build_database.py
python app.py --db flood_risk.db
```

Then open **http://localhost:8000** in your browser. Press `Ctrl + C` to stop the website.

The results are repeatable: every parcel is used, and the model uses fixed random seeds (5710 and 5711).

---

## Database design

- **Hierarchy:** State → County → Census Tract → Parcel, with the parent key stored in each table
- **14 tables in three groups:**
  - **Location:** `state`, `county`, `census_tract`, `place` (streets, towns, ZIP codes and landmarks for search)
  - **Flood map:** `flood_map`, `flood_zone_type`, `flood_area`, `bfe_line`
  - **Property:** `parcel`, `parcel_value`, `land_use`, `parcel_flood`, `parcel_risk`, `parcel_terrain`
- **`parcel_value`** is keyed by parcel and tax year, with land, building and total value and a land use code
- **`parcel_flood`** links parcels to flood areas (many-to-many) and records the percent of overlap
- **`parcel_risk`** holds each parcel's risk score, risk class and model estimate
- **`parcel_terrain`** holds each parcel's ground height, height above the nearest stream and local relief
- Every column, with its type and keys, is in `flood_risk_app/sql/01_schema.sql` and on the website's About page

### ER diagram

<p align="center">
  <img src="docs/er_diagram.png" alt="ER diagram of the flood risk database" width="100%">
</p>

---

## Queries

All 22 are in `flood_risk_app/sql/03_queries.sql` and run on the website's **Ask the data** page.

**Static (Q1–Q9, Q22)**
- Number and percent of high-risk parcels per county
- Top 10 tracts by percent of parcels at risk
- Total property value at risk per county
- Residential parcels and the most valuable parcels inside floodways
- Land use types most exposed per state
- Tracts with no high-risk parcels; parcels spanning more than one flood zone type
- Comparison of all counties
- Ground height inside vs. outside the high-risk area

**Dynamic (Q10–Q21)**
- Parcel by ID or address → flood zones, base flood elevation, tract
- Parcels by county and flood zone; parcels in a tract
- High-risk parcels in a value range within a county
- Roll-up of parcels and value at risk by county and tract
- Percent at risk for a tract; at-risk parcels and value for a ZIP code
- Parcels of a land use and size outside high-risk zones
- Percent of a parcel's area in each flood zone
- Parcels within a distance of a point in a chosen zone
- Tracts with more than a set percent of value at risk in a tax year
- Street, town or landmark → properties and risk
---

## Results

| | |
|---|---|
| Properties | 1,735,052 |
| Property–flood zone overlaps | 542,045 |
| High / Moderate / Low risk | 147,769 / 220,388 / 1,366,895 |

The prediction model was tested on 425,703 properties in Census tracts it never saw:

| Accuracy | Precision | Recall | F1 | ROC AUC |
|---|---|---|---|---|
| 0.895 | 0.521 | 0.482 | 0.501 | 0.868 |

Out of every 100 test properties, the model correctly flags 5 high-risk ones, misses 6 and raises 5 false
alarms. The other 84 are correctly marked as not high-risk. Its precision is about 5 times better than a
random guess (0.109).

---

## Limitations

- This is a class project, not an official flood determination. Official maps are at the
  [FEMA Flood Map Service Center](https://msc.fema.gov/).
- FEMA maps can be out of date, and flooding can happen outside mapped zones.
- The model is a second opinion only. It misses about half of the high-risk properties.
- Honolulu's parcel data has no street addresses, so its ZIP codes and place names come from the Census
  and USGS.
- The first database build is slow (Harris County alone takes 20–40 minutes on Colab).

---

## Team

- **Nahian Tasnim:** Honolulu County
- **Ange Mukundente:** Ashe County
- **Both:** Harris County, database and model design, and queries

**Contact:** nahian.tasnim@slu.edu · ange.mukundente@slu.edu
