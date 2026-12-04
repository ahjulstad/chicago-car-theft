import asyncio
from datetime import date, timedelta

from mistralai import workflows
from mistralai.workflows.testing import create_test_worker

from worker.workflows import car_theft_refresh as mod

WORKFLOW_EXECUTION_TIMEOUT = timedelta(seconds=30)


def test_compute_window_rolling():
    start, end, pstart, pend = mod.compute_window(date(2026, 12, 9), 92)
    assert end == date(2026, 12, 9)
    assert start == date(2026, 9, 8)
    assert pstart == date(2025, 9, 8)
    assert pend == date(2025, 12, 9)


def test_compute_window_leap_day_prior_year():
    _start, _end, pstart, pend = mod.compute_window(date(2028, 3, 1), 1)
    assert pstart == date(2027, 2, 28)
    assert pend == date(2027, 3, 1)


def test_summarize():
    rows = [
        {"arrest": "true"},
        {"arrest": "false"},
        {"arrest": "false"},
        {"arrest": "false"},
    ]
    stats = mod.summarize(rows, rows[:2])
    assert stats["total"] == 4
    assert stats["prior_year_total"] == 2
    assert stats["yoy_pct"] == 100.0
    assert stats["arrest_rate_pct"] == 25.0


@workflows.activity(name="fetch-mv-thefts")
async def stub_fetch(start: str, end: str) -> list[dict]:
    return [
        {
            "date": f"{start}T10:00:00.000",
            "description": "AUTOMOBILE",
            "arrest": "false",
            "community_area": "25",
            "location_description": "STREET",
        },
        {
            "date": f"{start}T11:00:00.000",
            "description": "AUTOMOBILE",
            "arrest": "true",
            "community_area": "25",
            "location_description": "STREET",
        },
    ]


@workflows.activity(name="build-dashboard")
async def stub_build(
    rows: list[dict], rows_prev: list[dict], window_start: str, window_end: str
) -> dict:
    return {
        "stats": mod.summarize(rows, rows_prev),
        "files": {"mv-theft-x/dash.png": "aGVsbG8="},
        "dir": "mv-theft-x",
        "png": "dash.png",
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
            {"dry_run": True},
            id="test-car-theft-refresh",
            task_queue="test-task-queue",
            execution_timeout=WORKFLOW_EXECUTION_TIMEOUT,
        )
        result = await asyncio.wait_for(handle.result(), timeout=45)
        assert result["total"] == 2
        assert result["prior_year_total"] == 2
        assert result["yoy_pct"] == 0.0
        assert result["arrest_rate_pct"] == 50.0
        assert result["pushed"] is False
        assert result["files"] == ["mv-theft-x/dash.png"]
