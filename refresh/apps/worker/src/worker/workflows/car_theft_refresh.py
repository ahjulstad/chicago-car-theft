import base64
import calendar
import json
import os
from datetime import date, timedelta

import pydantic
from mistralai import workflows
from mistralai.workflows import workflow

SOCRATA_ENDPOINT = "https://data.cityofchicago.org/resource/ijzp-q8t2.json"
MV_THEFT_WHERE = (
    "(primary_type='MOTOR VEHICLE THEFT' OR "
    "(primary_type='THEFT' AND description='MOTOR VEHICLE THEFT'))"
)
DEFAULT_YEARS = [2024, 2025, 2026]
DAYS_PER_MONTH = 30.4375
MONTH_LABELS = {"10": "Oct", "11": "Nov", "12": "Dec"}


class RefreshInput(pydantic.BaseModel):
    owner: str = "ahjulstad"
    repo: str = "chicago-car-theft"
    branch: str = "vibe/mv-theft-dashboard-2609e8"
    years: list[int] = DEFAULT_YEARS
    dry_run: bool = False


class RefreshOutput(pydantic.BaseModel):
    window_b: str
    window_a: str
    counts: dict[str, dict[str, int]]
    window_rates: dict[str, dict[str, float]]
    a_vs_b_pct: dict[str, float]
    monthly_rates: dict[str, dict[str, float]]
    files: list[str]
    pushed: bool


def year_windows(year: int) -> dict[str, date]:
    return {
        "fetch_start": date(year, 10, 1),
        "fetch_end": date(year + 1, 1, 1),
        "b_start": date(year, 10, 1),
        "b_end": date(year, 11, 19),
        "a_start": date(year, 11, 19),
        "a_end": date(year + 1, 1, 1),
    }


def window_days(year: int) -> dict[str, int]:
    w = year_windows(year)
    return {
        "b": (w["b_end"] - w["b_start"]).days,
        "a": (w["a_end"] - w["a_start"]).days,
    }


def split_windows(rows: list[dict], year: int) -> tuple[list[dict], list[dict]]:
    w = year_windows(year)
    b, a = [], []
    for r in rows:
        d = date.fromisoformat(str(r["date"])[:10])
        if w["b_start"] <= d < w["b_end"]:
            b.append(r)
        elif w["a_start"] <= d < w["a_end"]:
            a.append(r)
    return b, a


def count_rows(rows_b: list[dict], rows_a: list[dict]) -> dict:
    return {"b": len(rows_b), "a": len(rows_a)}


def rate_per_month(count: int, days: int) -> float:
    if days <= 0:
        return 0.0
    return round(count / days * DAYS_PER_MONTH, 1)


def pct_change(b: float, a: float) -> float:
    if b <= 0:
        return 0.0
    return round((a - b) / b * 100, 1)


def aggregate(rows: list[dict], year: int, detail: bool) -> dict:
    b, a = split_windows(rows, year)
    monthly: dict[str, int] = {}
    for r in rows:
        m = str(r["date"])[5:7]
        monthly[m] = monthly.get(m, 0) + 1
    out = {"b": len(b), "a": len(a), "monthly": monthly}
    if detail:
        daily: dict[str, int] = {}
        dow = [0] * 7
        hour = [0] * 24
        ca: dict[str, int] = {}
        for r in rows:
            d = date.fromisoformat(str(r["date"])[:10])
            daily[str(d)] = daily.get(str(d), 0) + 1
            dow[d.weekday()] += 1
            hour[int(str(r["date"])[11:13])] += 1
            area = str(r.get("community_area") or "")
            if area:
                ca[area] = ca.get(area, 0) + 1
        out["daily"] = sorted(daily.items())
        out["dow"] = dow
        out["hour"] = hour
        out["top_ca"] = sorted(ca.items(), key=lambda kv: kv[1], reverse=True)[:10]
    return out


def _socrata_fetch(start: str, end: str) -> list[dict]:
    import urllib.parse
    import urllib.request

    params = {
        "$select": "date,description,arrest,domestic,community_area,beat,district,location_description,latitude,longitude",
        "$where": f"{MV_THEFT_WHERE} AND date>='{start}T00:00:00' AND date<'{end}T00:00:00'",
        "$order": "date",
        "$limit": "50000",
    }
    url = SOCRATA_ENDPOINT + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=120) as resp:
        return json.loads(resp.read().decode())


@workflows.activity(
    name="fetch-year-range", start_to_close_timeout=timedelta(minutes=5)
)
async def fetch_year_range(start: str, end: str, year: int, detail: bool) -> dict:
    rows = _socrata_fetch(start, end)
    return aggregate(rows, year, detail)


@workflows.activity(
    name="build-compare-dashboard", start_to_close_timeout=timedelta(minutes=5)
)
async def build_compare_dashboard(
    year_agg: dict[str, dict], years: list[int], run_date: str
) -> dict:
    import io

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    import numpy as np
    import pandas as pd

    latest = max(years)
    counts = {
        str(y): {"b": year_agg[str(y)]["b"], "a": year_agg[str(y)]["a"]} for y in years
    }
    wd = {str(y): window_days(y) for y in years}
    window_rates = {
        str(y): {
            "b": rate_per_month(counts[str(y)]["b"], wd[str(y)]["b"]),
            "a": rate_per_month(counts[str(y)]["a"], wd[str(y)]["a"]),
        }
        for y in years
    }
    pct = {
        str(y): pct_change(window_rates[str(y)]["b"], window_rates[str(y)]["a"])
        for y in years
    }
    monthly_rates = {
        str(y): {
            m: rate_per_month(
                year_agg[str(y)]["monthly"].get(m, 0), calendar.monthrange(y, int(m))[1]
            )
            for m in ("10", "11", "12")
        }
        for y in years
    }

    dir_name = f"mv-theft-compare-{min(years)}-{max(years)}"
    png_name = f"chicago_mv_theft_compare_{min(years)}_{max(years)}.png"

    plt.rcParams.update(
        {"font.size": 10, "axes.titlesize": 12, "axes.titleweight": "bold"}
    )
    fig, axes = plt.subplots(2, 3, figsize=(17, 9.5))
    fig.suptitle(
        "Chicago Motor Vehicle Theft — CPD Reported Crimes (monthly rates, thefts per 30 days)\n"
        f"Oct 1 – Nov 18 vs Nov 19 – Dec 31, {min(years)}–{max(years)} (data as of {run_date})",
        fontsize=15,
        fontweight="bold",
    )

    colors = {2024: "#95a5a6", 2025: "#2c3e50", 2026: "#c0392b"}

    ax = axes[0, 0]
    months = ["10", "11", "12"]
    x = np.arange(3)
    w = 0.26
    for i, y in enumerate(years):
        vals = [monthly_rates[str(y)][m] for m in months]
        ax.bar(x + (i - 1) * w, vals, w, color=colors[y], label=str(y))
        for xi, v in zip(x + (i - 1) * w, vals):
            ax.text(xi, v + 3, f"{v:.0f}", ha="center", fontsize=8)
    ax.set_xticks(x, [MONTH_LABELS[m] for m in months])
    ax.set_title("A. Monthly rate by month and year")
    ax.set_ylabel("Thefts per 30 days")
    ax.legend(frameon=False, fontsize=9)

    ax = axes[0, 1]
    x = np.arange(len(years))
    w = 0.38
    ax.bar(
        x - w / 2,
        [window_rates[str(y)]["b"] for y in years],
        w,
        color="#2c3e50",
        label="Oct 1 – Nov 18 (49d)",
    )
    ax.bar(
        x + w / 2,
        [window_rates[str(y)]["a"] for y in years],
        w,
        color="#c0392b",
        label="Nov 19 – Dec 31 (43d)",
    )
    for xi, y in zip(x, years):
        ax.text(
            xi - w / 2,
            window_rates[str(y)]["b"] + 3,
            f"{window_rates[str(y)]['b']:.0f}",
            ha="center",
            fontsize=9,
        )
        ax.text(
            xi + w / 2,
            window_rates[str(y)]["a"] + 3,
            f"{window_rates[str(y)]['a']:.0f}",
            ha="center",
            fontsize=9,
        )
    ax.set_xticks(x, [str(y) for y in years])
    ax.set_title("B. Period rates (per 30 days), by year")
    ax.set_ylabel("Thefts per 30 days")
    ax.legend(frameon=False, fontsize=8)

    ax = axes[0, 2]
    ax.bar([str(y) for y in years], [pct[str(y)] for y in years], color="#e67e22")
    for i, y in enumerate(years):
        ax.text(
            i,
            pct[str(y)] + (0.5 if pct[str(y)] >= 0 else -1.5),
            f"{pct[str(y)]:+.1f}%",
            ha="center",
            fontsize=9,
        )
    ax.axhline(0, color="grey", lw=0.8)
    ax.set_title("C. Rate change: after vs before (%)")

    det = year_agg[str(latest)]
    ax = axes[1, 0]
    if det.get("daily"):
        daily = pd.Series({pd.Timestamp(d): c for d, c in det["daily"]})
        daily = daily.reindex(
            pd.date_range(
                year_windows(latest)["fetch_start"],
                year_windows(latest)["a_end"] - timedelta(days=1),
                freq="D",
            ),
            fill_value=0,
        )
        ax.plot(
            daily.index,
            daily.values,
            color="#c0392b",
            lw=0.9,
            alpha=0.55,
            label="Daily reports",
        )
        ax.plot(
            daily.index,
            daily.rolling(7, center=True).mean(),
            color="#2c3e50",
            lw=2.2,
            label="7-day avg",
        )
        ax.axvline(
            pd.Timestamp(year_windows(latest)["a_start"]), color="grey", ls="--", lw=1
        )
        ax.text(
            pd.Timestamp(year_windows(latest)["a_start"]),
            ax.get_ylim()[1] * 0.9,
            " Nov 19",
            fontsize=8,
            color="grey",
        )
    ax.set_title(f"D. Daily reports, {latest} (Oct 1 – Dec 31)")
    ax.legend(frameon=False, fontsize=9)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))

    ax = axes[1, 1]
    if det.get("dow"):
        ax.bar(
            ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
            det["dow"],
            color="#2c3e50",
        )
    ax.set_title(f"E. Reports by day of week, {latest}")

    ax = axes[1, 2]
    if det.get("top_ca"):
        labels = [f"Area {a}" for a, _ in det["top_ca"]][::-1]
        vals = [c for _, c in det["top_ca"]][::-1]
        ax.barh(labels, vals, color="#2c3e50")
        for i, v in enumerate(vals):
            ax.text(v + 3, i, str(v), va="center", fontsize=9)
        ax.set_xlim(0, max(vals) * 1.18)
    ax.set_title(f"F. Top 10 community areas, {latest}")

    kpi = "   ".join(f"{y}: {pct[str(y)]:+.1f}%" for y in years)
    fig.text(
        0.5,
        0.015,
        f"Rate change after vs before:  {kpi}",
        ha="center",
        fontsize=10,
        bbox={"boxstyle": "round,pad=0.5", "fc": "#f4f6f7", "ec": "#bdc3c7"},
    )
    fig.text(
        0.99,
        0.005,
        "Source: data.cityofchicago.org 'Crimes – 2001 to Present' (ijzp-q8t2)",
        ha="right",
        fontsize=7.5,
        color="grey",
    )
    fig.tight_layout(rect=[0, 0.075, 1, 0.93])
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150)
    plt.close(fig)

    summary_rows = []
    for y in years:
        row = {
            "year": y,
            "b_count": counts[str(y)]["b"],
            "a_count": counts[str(y)]["a"],
            "b_rate_per_30d": window_rates[str(y)]["b"],
            "a_rate_per_30d": window_rates[str(y)]["a"],
            "a_vs_b_pct": pct[str(y)],
        }
        for m in months:
            row[f"rate_{MONTH_LABELS[m].lower()}_per_30d"] = monthly_rates[str(y)][m]
        summary_rows.append(row)
    summary_csv = pd.DataFrame(summary_rows).to_csv(index=False)

    files = {
        f"{dir_name}/{png_name}": base64.b64encode(buf.getvalue()).decode(),
        f"{dir_name}/summary.csv": base64.b64encode(summary_csv.encode()).decode(),
    }
    return {
        "counts": counts,
        "window_rates": window_rates,
        "pct": pct,
        "monthly_rates": monthly_rates,
        "files": files,
    }


def _push_one_file(
    headers: dict,
    owner: str,
    repo: str,
    branch: str,
    path: str,
    b64_content: str,
    message: str,
) -> str:
    import urllib.error
    import urllib.request

    base = f"https://api.github.com/repos/{owner}/{repo}/contents/{path}"
    sha = None
    req = urllib.request.Request(base + f"?ref={branch}", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            sha = json.loads(resp.read().decode())["sha"]
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
    body = {"message": message, "content": b64_content, "branch": branch}
    if sha:
        body["sha"] = sha
    req = urllib.request.Request(
        base,
        data=json.dumps(body).encode(),
        headers={**headers, "Content-Type": "application/json"},
        method="PUT",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode())["commit"]["sha"]


@workflows.activity(
    name="push-files-to-github", start_to_close_timeout=timedelta(minutes=5)
)
async def push_files_to_github(
    owner: str,
    repo: str,
    branch: str,
    files: dict[str, str],
    message: str,
) -> list[str]:
    token = os.environ.get("GITHUB_TOKEN") or os.environ["github_token"]
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    return [
        _push_one_file(headers, owner, repo, branch, path, content, message)
        for path, content in files.items()
    ]


@workflows.workflow.define(name="car-theft-stats-refresh")
class CarTheftStatsRefresh:
    @workflows.workflow.entrypoint
    async def run(self, data: RefreshInput) -> RefreshOutput:
        now = workflow.now().date()
        latest = max(data.years)
        year_agg = {}
        for y in data.years:
            w = year_windows(y)
            year_agg[str(y)] = await fetch_year_range(
                w["fetch_start"].isoformat(),
                w["fetch_end"].isoformat(),
                y,
                y == latest,
            )
        built = await build_compare_dashboard(year_agg, data.years, now.isoformat())

        pushed = False
        if not data.dry_run:
            await push_files_to_github(
                data.owner,
                data.repo,
                data.branch,
                built["files"],
                f"Refresh Chicago MV theft comparison {min(data.years)}-{max(data.years)} ({now})",
            )
            pushed = True

        return RefreshOutput(
            window_b="Oct 1 - Nov 18",
            window_a="Nov 19 - Dec 31",
            counts=built["counts"],
            window_rates=built["window_rates"],
            a_vs_b_pct=built["pct"],
            monthly_rates=built["monthly_rates"],
            files=sorted(built["files"].keys()),
            pushed=pushed,
        )
