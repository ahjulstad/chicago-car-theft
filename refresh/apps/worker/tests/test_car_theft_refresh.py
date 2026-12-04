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


def test_a_vs_b():
    assert mod.a_vs_b([1, 2, 3, 4], [1, 2, 3, 4, 5]) == 25.0
    assert mod.a_vs_b([], [1]) == 0.0


@workflows.activity(name="fetch-year-range")
async def stub_fetch(start: str, end: str) -> list[dict]:
    return [
        {
            "date": "2026-10-15T10:00:00.000",
            "description": "AUTOMOBILE",
            "arrest": "false",
            "community_area": "25",
            "location_description": "STREET",
        },
        {
            "date": "2026-11-19T10:00:00.000",
            "description": "AUTOMOBILE",
            "arrest": "true",
            "community_area": "25",
            "location_description": "STREET",
        },
        {
            "date": "2026-12-05T10:00:00.000",
            "description": "AUTOMOBILE",
            "arrest": "false",
            "community_area": "8",
            "location_description": "STREET",
        },
    ]


@workflows.activity(name="build-compare-dashboard")
async def stub_build(year_rows: dict, years: list, run_date: str) -> dict:
    counts = {}
    pct = {}
    for y in years:
        b, a = mod.split_windows(year_rows[str(y)], y)
        counts[str(y)] = mod.count_rows(b, a)
        pct[str(y)] = mod.a_vs_b(b, a)
    return {
        "counts": counts,
        "pct": pct,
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
        assert result["pushed"] is False
        assert result["window_a"] == "Nov 19 - Dec 31"
