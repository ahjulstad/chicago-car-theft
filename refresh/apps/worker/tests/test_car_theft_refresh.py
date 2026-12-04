import asyncio
from datetime import date, timedelta

from mistralai import workflows
from mistralai.workflows.testing import create_test_worker

from worker.workflows import car_theft_refresh as mod

WORKFLOW_EXECUTION_TIMEOUT = timedelta(seconds=30)


def test_year_windows():
    w = mod.year_windows(2026)
    assert w["fetch_start"] == date(2026, 10, 1)
    assert w["fetch_end"] == date(2027, 1, 1)
    assert w["b_start"] == date(2026, 10, 1)
    assert w["b_end"] == date(2026, 11, 19)
    assert w["a_start"] == date(2026, 11, 19)
    assert w["a_end"] == date(2027, 1, 1)


def test_split_windows():
    rows = [
        {"date": "2026-10-15T10:00:00.000"},
        {"date": "2026-11-18T23:59:00.000"},
        {"date": "2026-11-19T00:01:00.000"},
        {"date": "2026-12-31T12:00:00.000"},
        {"date": "2027-01-01T00:00:00.000"},
    ]
    b, a = mod.split_windows(rows, 2026)
    assert len(b) == 2
    assert len(a) == 2


def test_aggregate_detail():
    rows = [
        {"date": "2026-10-15T10:00:00.000", "community_area": "25"},
        {"date": "2026-11-19T10:00:00.000", "community_area": "25"},
        {"date": "2026-12-05T22:00:00.000", "community_area": "8"},
    ]
    agg = mod.aggregate(rows, 2026, detail=True)
    assert agg["b"] == 1
    assert agg["a"] == 2
    assert agg["hour"][22] == 1
    assert agg["top_ca"][0] == ("25", 2)
    assert agg["monthly"] == {"10": 1, "11": 1, "12": 1}
    slim = mod.aggregate(rows, 2026, detail=False)
    assert "daily" not in slim


def test_rates():
    assert mod.rate_per_month(49, 49) == 30.4
    assert mod.rate_per_month(0, 49) == 0.0
    assert mod.pct_change(100.0, 80.0) == -20.0
    wd = mod.window_days(2026)
    assert wd == {"b": 49, "a": 43}


@workflows.activity(name="fetch-year-range")
async def stub_fetch(start: str, end: str, year: int, detail: bool) -> dict:
    rows = [
        {"date": "2026-10-15T10:00:00.000", "community_area": "25"},
        {"date": "2026-11-19T10:00:00.000", "community_area": "25"},
        {"date": "2026-12-05T10:00:00.000", "community_area": "8"},
    ]
    return mod.aggregate(rows, year, detail)


@workflows.activity(name="build-compare-dashboard")
async def stub_build(year_agg: dict, years: list, run_date: str) -> dict:
    counts = {
        str(y): {"b": year_agg[str(y)]["b"], "a": year_agg[str(y)]["a"]} for y in years
    }
    wd = mod.window_days(years[0])
    rates = {
        str(y): {
            "b": mod.rate_per_month(counts[str(y)]["b"], wd["b"]),
            "a": mod.rate_per_month(counts[str(y)]["a"], wd["a"]),
        }
        for y in years
    }
    pct = {
        str(y): mod.pct_change(rates[str(y)]["b"], rates[str(y)]["a"]) for y in years
    }
    return {
        "counts": counts,
        "pct": pct,
        "window_rates": rates,
        "monthly_rates": {},
        "files": {"mv-theft-compare-x/dash.png": "aGVsbG8="},
    }


@workflows.activity(name="push-files-to-github")
async def stub_push(
    owner: str, repo: str, branch: str, files: dict, message: str
) -> list[str]:
    return ["abc123"]


async def test_workflow_dry_run(temporal_env):
    async with create_test_worker(
        temporal_env,
        workflows=[mod.CarTheftStatsRefresh],
        activities=[stub_fetch, stub_build, stub_push],
    ):
        handle = await temporal_env.client.start_workflow(
            "car-theft-stats-refresh",
            {"years": [2026], "dry_run": True},
            id="test-car-theft-refresh",
            task_queue="test-task-queue",
            execution_timeout=WORKFLOW_EXECUTION_TIMEOUT,
        )
        result = await asyncio.wait_for(handle.result(), timeout=45)
        assert result["counts"]["2026"] == {"b": 1, "a": 2}
        assert result["a_vs_b_pct"]["2026"] == 100.0
        assert result["window_rates"]["2026"]["b"] == 30.4
        assert result["pushed"] is False
        assert result["window_a"] == "Nov 19 - Dec 31"
