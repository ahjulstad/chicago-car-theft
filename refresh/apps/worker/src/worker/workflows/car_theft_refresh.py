import base64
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


class RefreshInput(pydantic.BaseModel):
    owner: str = "ahjulstad"
    repo: str = "chicago-car-theft"
    branch: str = "vibe/mv-theft-dashboard-2609e8"
    window_days: int = 92
    dry_run: bool = False


class RefreshOutput(pydantic.BaseModel):
    window_start: str
    window_end: str
    total: int
    prior_year_total: int
    yoy_pct: float
    arrest_rate_pct: float
    files: list[str]
    pushed: bool


def _minus_one_year(d: date) -> date:
    try:
        return d.replace(year=d.year - 1)
    except ValueError:
        return d.replace(year=d.year - 1, day=28)


def compute_window(now: date, window_days: int) -> tuple[date, date, date, date]:
    end = now
    start = end - timedelta(days=window_days)
    return start, end, _minus_one_year(start), _minus_one_year(end)


def summarize(rows: list[dict], rows_prev: list[dict]) -> dict:
    total = len(rows)
    arrests = sum(1 for r in rows if str(r.get("arrest")).lower() == "true")
    prev = len(rows_prev)
    return {
        "total": total,
        "prior_year_total": prev,
        "yoy_pct": round((total - prev) / prev * 100, 1) if prev else 0.0,
        "arrest_rate_pct": round(arrests / total * 100, 1) if total else 0.0,
    }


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


@workflows.activity(name="fetch-mv-thefts", start_to_close_timeout=timedelta(minutes=5))
async def fetch_mv_thefts(start: str, end: str) -> list[dict]:
    return _socrata_fetch(start, end)


@workflows.activity(name="build-dashboard", start_to_close_timeout=timedelta(minutes=5))
async def build_dashboard(
    rows: list[dict],
    rows_prev: list[dict],
    window_start: str,
    window_end: str,
) -> dict:
    import io

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    import numpy as np
    import pandas as pd

    stats = summarize(rows, rows_prev)
    df = pd.DataFrame(rows)
    df_prev = pd.DataFrame(rows_prev)
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None)
    if not df_prev.empty:
        df_prev["date"] = pd.to_datetime(df_prev["date"]).dt.tz_localize(None)

    dir_name = f"mv-theft-{window_start.replace('-', '')}-{window_end.replace('-', '')}"
    png_name = f"chicago_mv_theft_{window_start}_to_{window_end}.png"

    plt.rcParams.update(
        {"font.size": 10, "axes.titlesize": 12, "axes.titleweight": "bold"}
    )
    fig, axes = plt.subplots(2, 3, figsize=(17, 9.5))
    fig.suptitle(
        f"Chicago Motor Vehicle Theft — CPD Reported Crimes\n{window_start} to {window_end} (rolling 3-month window)",
        fontsize=15,
        fontweight="bold",
    )

    ax = axes[0, 0]
    daily = (
        df.set_index("date")
        .resample("D")
        .size()
        .reindex(pd.date_range(window_start, window_end, freq="D"), fill_value=0)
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
    ax.set_title("A. Daily theft reports")
    ax.legend(frameon=False, fontsize=9)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))

    ax = axes[0, 1]
    m_cur = (
        df.groupby(df["date"].dt.to_period("M")).size()
        if not df.empty
        else pd.Series(dtype=int)
    )
    m_prev = (
        df_prev.groupby(df_prev["date"].dt.to_period("M")).size()
        if not df_prev.empty
        else pd.Series(dtype=int)
    )
    months = sorted(set(m_cur.index) | set(m_prev.index))
    x = np.arange(len(months))
    w = 0.38
    ax.bar(
        x - w / 2,
        [int(m_prev.get(m, 0)) for m in months],
        w,
        color="#95a5a6",
        label="Prior year",
    )
    ax.bar(
        x + w / 2,
        [int(m_cur.get(m, 0)) for m in months],
        w,
        color="#c0392b",
        label="Current",
    )
    ax.set_xticks(x, [str(m) for m in months])
    ax.set_title("B. Monthly totals vs prior year")
    ax.legend(frameon=False, fontsize=9)

    ax = axes[0, 2]
    dow = (
        df["date"].dt.dayofweek.value_counts().reindex(range(7), fill_value=0)
        if not df.empty
        else pd.Series([0] * 7)
    )
    labels = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    ax.bar(labels, dow.values, color="#2c3e50")
    ax.set_title("C. Reports by day of week")

    ax = axes[1, 0]
    hr = (
        df["date"].dt.hour.value_counts().reindex(range(24), fill_value=0)
        if not df.empty
        else pd.Series([0] * 24)
    )
    ax.bar(hr.index, hr.values, color="#c0392b")
    ax.set_title("D. Reports by hour of day")
    ax.set_xlabel("Hour")
    ax.set_xticks(range(0, 24, 2))

    ax = axes[1, 1]
    if not df.empty:
        ca = df["community_area"].dropna().astype(float).value_counts().head(10)
        ax.barh(
            [f"Area {int(a)}" for a in ca.index][::-1], ca.values[::-1], color="#2c3e50"
        )
    ax.set_title("E. Top 10 community areas")

    ax = axes[1, 2]
    if not df.empty:
        desc = df["description"].value_counts().head(8)
        ax.barh(desc.index[::-1], desc.values[::-1], color="#c0392b")
    ax.set_title("F. Vehicle type (top 8)")
    ax.tick_params(axis="y", labelsize=8.5)

    kpi = (
        f"Window: {window_start} to {window_end}\n"
        f"Total: {stats['total']:,}  ({stats['yoy_pct']:+.1f}% YoY)\n"
        f"Arrest rate: {stats['arrest_rate_pct']:.1f}%"
    )
    fig.text(
        0.5,
        0.015,
        kpi,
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

    files = {
        f"{dir_name}/{png_name}": base64.b64encode(buf.getvalue()).decode(),
        f"{dir_name}/mv_current.csv": base64.b64encode(
            df.to_csv(index=False).encode()
        ).decode(),
        f"{dir_name}/mv_prior_year.csv": base64.b64encode(
            df_prev.to_csv(index=False).encode()
        ).decode(),
    }
    return {"stats": stats, "files": files, "dir": dir_name, "png": png_name}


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
    token = os.environ["github_token"]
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
        start, end, pstart, pend = compute_window(now, data.window_days)
        rows = await fetch_mv_thefts(start.isoformat(), end.isoformat())
        rows_prev = await fetch_mv_thefts(pstart.isoformat(), pend.isoformat())
        built = await build_dashboard(
            rows, rows_prev, start.isoformat(), end.isoformat()
        )
        stats = built["stats"]

        pushed = False
        if not data.dry_run:
            await push_files_to_github(
                data.owner,
                data.repo,
                data.branch,
                built["files"],
                f"Refresh Chicago MV theft stats {start}..{end}",
            )
            pushed = True

        return RefreshOutput(
            window_start=start.isoformat(),
            window_end=end.isoformat(),
            total=stats["total"],
            prior_year_total=stats["prior_year_total"],
            yoy_pct=stats["yoy_pct"],
            arrest_rate_pct=stats["arrest_rate_pct"],
            files=sorted(built["files"].keys()),
            pushed=pushed,
        )
