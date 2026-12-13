# San Francisco transit and job accessibility

Physical distance is not the same as access. This project estimates how many San Francisco jobs are within a 15-, 30-, or 45-minute scheduled Muni-and-walking journey from each census tract.

## Quick start

Python 3.10+.

1. Review the SFMTA transit data license at https://www.sfmta.com/reports/gtfs-transit-data and download the production GTFS ZIP from https://data.sf.gov/Transportation/SFMTA-General-Transit-Feed-Specification-GTFS-Prod/dni7-qpv3.
2. Install dependencies and select a weekday contained in that feed's service calendar.
3. Run:

```bash
python -m pip install -r requirements.txt
python -m unittest test_accessibility
python accessibility.py --gtfs /path/to/muni.zip --date 2026-12-14 --departure 08:00
```

The date above is an example, not a guarantee of service coverage. Census employment and tract geometry download automatically and are cached. Optional: set CENSUS_API_KEY to add ACS median household income and household counts. No key is needed for the core routing analysis.

## Approach

- Aggregate 2023 LODES workplace jobs (all jobs, C000) from census blocks to San Francisco tracts.
- Use TIGER/Line tract internal points as representative origin and destination coordinates, with a metric projection (EPSG:26910).
- Parse scheduled GTFS trips for the selected date, honoring calendar exceptions and regular pickup/dropoff restrictions.
- Scan chronological transit connections for earliest arrival, accounting for initial walking, waiting, staying aboard, walking transfers, a 60-second transfer buffer and final walking. Approximate pedestrian legs as straight-line movement at 1.2 m/s, with an 800 m cap per access, egress or transfer leg. Direct walking is also considered.
- Sum employment counts at destination tracts reachable within each time budget. Compare the result with straight-line distance from a fixed downtown point. Optionally compare tract income with accessibility.

## Outputs

- accessibility.csv: tract jobs, distance to downtown, 15/30/45-minute reachable job counts, optional income and household counts.
- accessibility.geojson: same measures with tract geography.
- accessibility.png: three choropleths with a common color scale.
- distance_vs_access.png: distance compared with 30-minute job access.
- income_vs_access.png: optional comparison of income and job access.
- run.json: service date, departure, feed checksum, assumptions and counts.

## Limitations

This is a scheduled-service model, not a real-time trip planner. It models Muni only, not BART, Caltrain or all regional transit. All destinations are inside San Francisco County, and employment counts represent jobs, not vacancies. A tract's jobs are placed at one representative point, not individual workplaces. Walking distances ignore street topology, hills, pedestrian barriers and station entrances. Walking transfers use geometric proximity rather than GTFS transfer rules or station pathways. Frequency-based service and missing stop times are rejected rather than silently imputed. Service times from the previous day, after-midnight departure windows, and timed transfers are not modeled. Use a daytime departure. The 2023 jobs, 2024 tract/ACS geography and schedule date differ. Tract income associations are descriptive, not causal or individual-level findings. The input dataset and results must be checked before interpreting empirical patterns.

## Data sources

- SFMTA GTFS data and license: https://www.sfmta.com/reports/gtfs-transit-data
- DataSF production feed: https://data.sf.gov/Transportation/SFMTA-General-Transit-Feed-Specification-GTFS-Prod/dni7-qpv3
- GTFS schedule reference: https://gtfs.org/documentation/schedule/reference/
- Census LODES: https://lehd.ces.census.gov/data/
- 2023 California WAC: https://lehd.ces.census.gov/data/lodes/LODES8/ca/wac/ca_wac_S000_JT00_2023.csv.gz
- TIGER/Line: https://www.census.gov/geographies/mapping-files/2024/geo/tiger-line-file.html
- ACS median income: https://api.census.gov/data/2024/acs/acs5/groups/B19013.html

Initial implementation developed with AI assistance. Live data validation and independent review are pending; no empirical findings are claimed.
