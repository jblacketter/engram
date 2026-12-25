"""Dates that people and agents read use the owner's time zone."""

import importlib.util
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from core.localtime import local_date, local_iso
from mcp_server.tools.search import _serialize_results, list_recent_memories

HOOK = Path(__file__).resolve().parent.parent / "integrations" / "claude-code" / "engram_recall.py"
EVENING = datetime(2026, 12, 25, 1, 30, tzinfo=timezone.utc)  # Dec 24, 5:30 PM Pacific


@pytest.fixture
def pacific(settings):
    settings.TIME_ZONE = "America/Los_Angeles"


def test_server_dates_are_local(pacific):
    assert local_date(EVENING) == "2026-12-24"
    assert local_iso(EVENING) == "2026-12-24T17:30:00-08:00"
    assert local_iso(None) is None
    [row] = json.loads(_serialize_results([{"created_at": EVENING}]))
    assert row["created_at"] == "2026-12-24T17:30:00-08:00"


@pytest.mark.asyncio
async def test_after_without_a_zone_means_local_midnight(pacific):
    with patch(
        "core.services.memory_service.list_recent", new_callable=AsyncMock, return_value=[]
    ) as listed:
        await list_recent_memories.fn(after="2026-12-24")
    assert listed.call_args.kwargs["after"] == datetime(2026, 12, 24, 8, tzinfo=timezone.utc)


def test_hook_uses_this_machines_zone(monkeypatch):
    spec = importlib.util.spec_from_file_location("engram_recall", HOOK)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    time.tzset()
    try:
        assert hook.local_day("2026-12-25T01:30:00Z") == "2026-12-24"
        assert hook.local_day("2026-12-25T01:30:00.123456+00:00") == "2026-12-24"
        assert hook.local_day("2026-12-25") == "2026-12-25"
        assert hook.local_day("garbage") == "garbage"
        assert hook.local_day(None) == ""
    finally:
        monkeypatch.undo()
        time.tzset()
