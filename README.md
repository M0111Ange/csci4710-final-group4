# A Database for Climatic and Geographic Risk

**Group 4:** Nahian Tasnim, Ange Mukundente

**Instructor:** Ryan Johnson

## Overview

This project builds a relational database that shows which properties and neighborhoods in the United States are at risk of flooding, and how much property value is exposed. It combines three public datasets: FEMA flood hazard zones, county property (parcel) data, and Census tracts. Election data for each state studied is also included, so users can see who holds authority over an area alongside its flood risk.

## Scope

We start with Harris County, Texas, as a proof of concept. We then add Ashe County, North Carolina (Ange) and Honolulu County, Hawaii (Nahian). If time allows, we will extend coverage to more counties in North Carolina and Hawaii, and possibly California and Florida.

Optional stretch goals, pursued only once the core system works, are adding rainfall and weather data to link heavy rain events to flood zones and tracts, covering more counties, and expanding to state-level flood risk.

## Data Sources

- **FEMA National Flood Hazard Layer (NFHL):** flood zones and base flood elevations, from the FEMA Map Service Center.
- **County property parcels:** parcel shapefiles and appraisal data from each county.
- **Census tracts:** Census TIGER/Line files.
- **Election results:** not yet finalized; we are considering the MIT Election Data and Science Lab (MEDSL).

## Database Design

The database follows the hierarchy State, County, Census Tract, Parcel, with a parent key stored in each table.

The geographic and property tables are `state`, `county`, `census_tract`, `parcel`, `parcel_value` (keyed by parcel and tax year, with land, building, and total value and a land use code), and `land_use`.

The flood tables are `flood_map`, `flood_zone_type`, `flood_area`, `bfe_line`, and `parcel_flood`, which links parcels to flood areas and records the percent of overlap.

The election tables are `office`, `candidate`, and `election_result`, which records votes and the winner for each office, county, and year.

## Planned Queries

**Static queries** include the number and percent of parcels in high-risk flood zones per county, the top 10 tracts by percent of parcels at risk, total at-risk property value alongside the winning party, residential parcels and the most valuable parcels inside floodways, land use types most exposed per state, tracts with no high-risk parcels, parcels spanning multiple flood zones, exposure by elected leader, and a comparison of all counties in the database.

**Dynamic queries** let users look up a parcel by ID or address to see its flood zones, base flood elevation, and tract; list parcels by county and flood zone code; list parcels in a tract by GEOID; filter high-risk parcels by value range within a county; and roll up parcel counts and values by county and tract for a chosen state or county.

## Team Roles

Nahian Tasnim is the proposal author and leads the Honolulu County data. Ange Mukundente leads the Ashe County data. Both members work together on the shared database design and queries, with Harris County as the starting point for the team.
