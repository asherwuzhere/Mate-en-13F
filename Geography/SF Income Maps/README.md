# San Francisco income maps

How much does a map change when the data stays the same but the boundaries change?

This Python project compares household income distributions across census block groups, census tracts, and two alternate 2 km spatial groupings in San Francisco County. It is an exploration of the modifiable areal unit problem (MAUP).

## Run

Python 3.10 or newer.

```bash
python -m pip install -r requirements.txt
export CENSUS_API_KEY="your-key"
python income_maps.py
python -m unittest test_income_maps
```

Get a free Census API key at https://api.census.gov/data/key_signup.html. The key is read from the environment and is never stored in this repository. The first run downloads California block-group geometry to a local cache.

## Method

- Use the 2020–2024 ACS five-year estimates, table B19001: total households and the nine income categories below $50,000 (2024 dollars).
- Join block-group estimates to 2024 TIGER/Line geography by GEOID; exclude zero-household or invalid records.
- Compare original block groups, tracts, 2 km grid assignments and a grid shifted 1 km east and north. The grid is an assignment of whole block groups by representative point, not an exact square-polygon intersection.
- For every aggregation, calculate the household-weighted citywide share, weighted standard deviation of zone-level shares (percentage points), and the share of households living in zones where at least half of households earn below $50,000.
- Verify that household counts and below-threshold counts are invariant. Use identical map color scales.

Output: summary.csv, block_groups.csv, income_maps.png. The source data are public; no individual household or voter information is used.

## Interpretation and limitations

A coarser grouping may smooth local contrasts, while shifting boundaries may alter the apparent concentration of lower-income households. The weighted between-zone standard deviation measures spatial variation of estimated proportions, not overall individual income inequality or a segregation index. ACS estimates have sampling uncertainty; this exploratory version does not propagate margins of error. Income under $50,000 is an illustrative threshold, not an official poverty measure. Census block groups are already aggregates, so nothing here identifies street-level household income or establishes causal effects. No empirical findings are claimed until the live analysis is run and reviewed.

## Sources

- ACS table B19001: https://api.census.gov/data/2024/acs/acs5/groups/B19001.html
- ACS five-year data: https://www.census.gov/data/developers/data-sets/acs-5year.2024.html
- TIGER/Line 2024: https://www.census.gov/geographies/mapping-files/2024/geo/tiger-line-file.html

Initial implementation developed with AI assistance. Review and run the analysis before relying on its outputs.
