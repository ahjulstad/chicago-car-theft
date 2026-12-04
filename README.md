# chicago-car-theft

Visual analysis of Chicago motor-vehicle theft from CPD reported-crime data.

## Contents
- `sep-nov-2026/chicago_mv_theft_sep_nov_2026.png` — 6-panel dashboard for Sep 1 – Nov 30, 2026 (last three full months as of 2026-12-04)
- `sep-nov-2026/fetch.py` — pulls records from the City of Chicago Data Portal (`Crimes – 2001 to Present`, dataset `ijzp-q8t2`)
- `sep-nov-2026/plot.py` — builds the dashboard from the CSVs
- `sep-nov-2026/mv_2026.csv`, `mv_2025.csv` — records for Sep–Nov 2026 and Sep–Nov 2025

## Headline numbers (Sep–Nov 2026)
- 4,067 vehicle-theft reports (~44.7/day), **-10.4% YoY** vs 4,540 in Sep–Nov 2025
- Monthly: Sep 1,482 (+7.0%), Oct 1,468 (-15.2%), Nov 1,117 (-21.5%)
- Top community areas: Austin (230), West Garfield Park (171), Humboldt Park (164), Englewood (142), Near West Side (132)
- Arrests: 137 (3.4%)

## Reproduce
```
pip install pandas matplotlib
python3 sep-nov-2026/fetch.py   # re-downloads fresh data
python3 sep-nov-2026/plot.py    # regenerates the PNG
```

Source: [CPD Reported Crimes dashboard — Chicago Office of Inspector General](https://igchicago.org/information-portal/data-dashboards/cpd-reported-crimes/), data via data.cityofchicago.org.
