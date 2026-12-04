import json, os, urllib.request, urllib.parse
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

df = pd.read_csv(os.path.join(HERE, "mv_2026.csv"), parse_dates=["date"])
df25 = pd.read_csv(os.path.join(HERE, "mv_2025.csv"), parse_dates=["date"])
df["date"] = df["date"].dt.tz_localize(None)
df25["date"] = df25["date"].dt.tz_localize(None)

# Community area names
try:
    u = "https://data.cityofchicago.org/resource/igwz-8jzy.json?" + urllib.parse.urlencode(
        {"$select": "area_numbe,community", "$limit": "100"})
    ca = pd.DataFrame(json.loads(urllib.request.urlopen(u, timeout=60).read()))
    ca["area_numbe"] = ca["area_numbe"].astype(float)
    camap = dict(zip(ca["area_numbe"], ca["community"].str.title()))
except Exception as e:
    print("community area lookup failed:", e)
    camap = {}

start, end = df["date"].min(), df["date"].max()
total = len(df)
daily_avg = total / 91.0
arrest_rate = df["arrest"].astype(str).str.lower().eq("true").mean() * 100
yoy = (len(df) - len(df25)) / len(df25) * 100

plt.rcParams.update({"font.size": 10, "axes.titlesize": 12, "axes.titleweight": "bold",
                     "figure.facecolor": "white"})
fig, axes = plt.subplots(2, 3, figsize=(17, 9.5))
fig.suptitle("Chicago Motor Vehicle Theft — CPD Reported Crimes\n"
             f"September 1 – November 30, 2026 (last three full months, retrieved 2026-12-04)",
             fontsize=15, fontweight="bold")

C26, C25 = "#c0392b", "#95a5a6"

# A: daily trend
ax = axes[0, 0]
daily = df.set_index("date").resample("D").size().reindex(
    pd.date_range("2026-09-01", "2026-11-30"), fill_value=0)
ax.plot(daily.index, daily.values, color=C26, lw=0.9, alpha=0.55, label="Daily reports")
ax.plot(daily.index, daily.rolling(7, center=True).mean(), color="#2c3e50", lw=2.2,
        label="7-day rolling avg")
for m in ["2026-10-01", "2026-11-01"]:
    ax.axvline(pd.Timestamp(m), color="grey", ls=":", lw=1)
ax.set_title("A. Daily theft reports")
ax.set_ylabel("Reports per day")
ax.legend(frameon=False, fontsize=9)
ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))

# B: monthly 2026 vs 2025
ax = axes[0, 1]
m26 = df.groupby(df["date"].dt.to_period("M")).size()
m25 = df25.groupby(df25["date"].dt.to_period("M")).size()
months26 = pd.period_range("2026-09", "2026-11", freq="M")
months25 = pd.period_range("2025-09", "2025-11", freq="M")
x = np.arange(3); w = 0.38
ax.bar(x - w/2, [m25.get(m, 0) for m in months25], w, color=C25, label="Sep–Nov 2025")
ax.bar(x + w/2, [m26.get(m, 0) for m in months26], w, color=C26, label="Sep–Nov 2026")
for xi, m6, m5 in zip(x, months26, months25):
    d = (m26.get(m6, 0) - m25.get(m5, 0)) / m25.get(m5, 0) * 100
    ax.text(xi + w/2, m26.get(m6, 0) + 15, f"{d:+.1f}%", ha="center", fontsize=9, fontweight="bold")
ax.set_xticks(x, [m.strftime("%b %Y") for m in months26])
ax.set_title("B. Monthly totals, 2026 vs 2025")
ax.set_ylabel("Thefts")
ax.legend(frameon=False, fontsize=9)
ax.set_ylim(0, max(m25.max(), m26.max()) * 1.18)

# C: day of week
ax = axes[0, 2]
dow = df["date"].dt.dayofweek.value_counts().reindex(range(7), fill_value=0)
labels = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
ax.bar(labels, dow.values, color="#2c3e50")
for i, v in enumerate(dow.values):
    ax.text(i, v + 6, str(v), ha="center", fontsize=9)
ax.set_title("C. Reports by day of week")
ax.set_ylabel("Thefts (3 months)")
ax.set_ylim(0, dow.max() * 1.15)

# D: hour of day
ax = axes[1, 0]
hr = df["date"].dt.hour.value_counts().reindex(range(24), fill_value=0).sort_index()
ax.bar(hr.index, hr.values, color="#c0392b")
ax.set_title("D. Reports by hour of day")
ax.set_xlabel("Hour"); ax.set_ylabel("Thefts (3 months)")
ax.set_xticks(range(0, 24, 2))

# E: top community areas
ax = axes[1, 1]
ca_counts = (df["community_area"].dropna().astype(float).value_counts().head(10))
names = [camap.get(a, f"Area {int(a)}") for a in ca_counts.index][::-1]
ax.barh(names, ca_counts.values[::-1], color="#2c3e50")
for i, v in enumerate(ca_counts.values[::-1]):
    ax.text(v + 4, i, str(v), va="center", fontsize=9)
ax.set_title("E. Top 10 community areas")
ax.set_xlabel("Thefts (3 months)")
ax.set_xlim(0, ca_counts.max() * 1.18)

# F: vehicle type + KPIs
ax = axes[1, 2]
desc = df["description"].value_counts().head(8)
ax.barh(desc.index[::-1], desc.values[::-1], color="#c0392b")
for i, v in enumerate(desc.values[::-1]):
    ax.text(v + 3, i, str(v), va="center", fontsize=9)
ax.set_title("F. Vehicle type (top 8 descriptions)")
ax.set_xlabel("Thefts (3 months)")
ax.set_xlim(0, desc.max() * 1.18)
ax.tick_params(axis="y", labelsize=8.5)

kpi = (f"Total thefts (Sep–Nov 2026):  {total:,}\n"
       f"Daily average:  {daily_avg:.1f}\n"
       f"Same period 2025:  {len(df25):,}  ({yoy:+.1f}% YoY)\n"
       f"Arrests made:  {int((df['arrest'].astype(str).str.lower()=='true').sum())}  ({arrest_rate:.1f}%)\n"
       f"Window:  {start.date()} to {end.date()}")
fig.text(0.5, 0.015, kpi, ha="center", fontsize=10,
         bbox=dict(boxstyle="round,pad=0.5", fc="#f4f6f7", ec="#bdc3c7"))
fig.text(0.99, 0.005, "Source: City of Chicago Data Portal, 'Crimes – 2001 to Present' (ijzp-q8t2), via CPD Reported Crimes dashboard (igchicago.org)",
         ha="right", fontsize=7.5, color="grey")

fig.tight_layout(rect=[0, 0.075, 1, 0.93])
fig.savefig(os.path.join(HERE, "chicago_mv_theft_sep_nov_2026.png"), dpi=150)
print("saved. total", total, "yoy %.1f" % yoy, "arrest %.1f%%" % arrest_rate)
print("top desc:\n", df["description"].value_counts().head(8))
print("top areas:\n", ca_counts)
