import json, urllib.request, urllib.parse, pandas as pd
import os

HERE = os.path.dirname(os.path.abspath(__file__))

BASE = "https://data.cityofchicago.org/resource/ijzp-q8t2.json"

def query(params):
    url = BASE + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=120) as r:
        return json.loads(r.read().decode())

WHERE_MV = ("(primary_type='MOTOR VEHICLE THEFT' OR "
            "(primary_type='THEFT' AND description='MOTOR VEHICLE THEFT'))")

def fetch_window(start, end, tag):
    rows = query({
        "$select": "date,description,arrest,domestic,community_area,beat,district,location_description,latitude,longitude",
        "$where": f"{WHERE_MV} AND date>='{start}T00:00:00' AND date<'{end}T00:00:00'",
        "$order": "date",
        "$limit": "50000",
    })
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(HERE, f"mv_{tag}.csv"), index=False)
    print(tag, len(df))
    return df

# Last three full months as of 2026-12-04: Sep, Oct, Nov 2026
df26 = fetch_window("2026-09-01", "2026-12-01", "2026")
# Same window one year earlier for YoY
df25 = fetch_window("2025-09-01", "2025-12-01", "2025")

for start, end, tag in [("2026-09-01","2026-12-01","total2026"),("2025-09-01","2025-12-01","total2025")]:
    n = query({"$select":"count(*)","$where":f"date>='{start}T00:00:00' AND date<'{end}T00:00:00'"})[0]["count"]
    print(tag, "all reported crimes:", n)

for tag, start, end in [("2026","2026-09-01","2026-12-01"),("2025","2025-09-01","2025-12-01")]:
    a = query({"$select":"count(*)","$where":f"{WHERE_MV} AND arrest=true AND date>='{start}T00:00:00' AND date<'{end}T00:00:00'"})[0]["count"]
    print(tag, "MV theft arrests:", a)
