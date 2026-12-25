"""Only one identity sync at a time, against real Postgres."""

import asyncio
import threading
from io import StringIO
from unittest.mock import patch

import pytest
from asgiref.sync import async_to_sync
from django.core.management import call_command
from django.db import connection

from core.models import Memory
from core.services import identity_service
from core.services.identity_service import IdentitySyncBusy
from mcp_server.tools.onboard import sync_identity

VECTOR = [0.1] * 768
TIMEOUT = 5

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def root(tmp_path, settings):
    settings.ENGRAM_IDENTITY_DIR = str(tmp_path)
    settings.EMBEDDING_PROVIDER = "ollama"
    (tmp_path / "identity.md").write_text("me")
    return tmp_path


async def fast_embed(*args, **kwargs):
    return VECTOR


def test_overlap_from_another_thread_is_refused(root):
    embedding, finish = threading.Event(), threading.Event()
    outcome = {}

    async def slow_embed(*args, **kwargs):
        embedding.set()
        await asyncio.to_thread(finish.wait, TIMEOUT)
        return VECTOR

    def first():
        try:
            outcome["report"] = async_to_sync(identity_service.sync)(root)
        finally:
            connection.close()

    with patch("core.services.memory_service.embed", new=slow_embed):
        thread = threading.Thread(target=first)
        thread.start()
        try:
            assert embedding.wait(TIMEOUT)
            with pytest.raises(IdentitySyncBusy):
                async_to_sync(identity_service.sync)(root)
            for flags in ({"prune": True}, {"repair_duplicates": True}):
                stderr = StringIO()
                with pytest.raises(SystemExit) as exc:
                    call_command("sync_identity", stderr=stderr, **flags)
                assert exc.value.code == 1
                assert "already running" in stderr.getvalue()
            assert Memory.objects.count() == 0
        finally:
            finish.set()
            thread.join(TIMEOUT)

        assert len(outcome["report"]["created"]) == 1
        assert Memory.objects.count() == 1
    # Released: the next run proceeds and finds nothing to do.
    assert async_to_sync(identity_service.sync)(root)["skipped"] == ["identity.md"]


@pytest.mark.asyncio
async def test_overlap_in_one_event_loop_is_refused(root):
    """The MCP case: both calls share Django's default connection."""
    embedding, finish = asyncio.Event(), asyncio.Event()

    async def slow_embed(*args, **kwargs):
        embedding.set()
        await finish.wait()
        return VECTOR

    with patch("core.services.memory_service.embed", new=slow_embed):
        first = asyncio.create_task(sync_identity.fn())
        await asyncio.wait_for(embedding.wait(), TIMEOUT)
        second = await asyncio.wait_for(sync_identity.fn(), TIMEOUT)
        assert "already running" in second
        finish.set()
        assert "created: 1" in await asyncio.wait_for(first, TIMEOUT)
    assert await Memory.objects.acount() == 1


@pytest.mark.asyncio
async def test_lock_is_released_after_failure_and_cancellation(root):
    with patch.object(identity_service, "scan_files", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError):
            await identity_service.sync(root)

    started = asyncio.Event()

    async def hang(*args, **kwargs):
        started.set()
        await asyncio.Event().wait()

    with patch("core.services.memory_service.embed", new=hang):
        task = asyncio.create_task(identity_service.sync(root))
        await asyncio.wait_for(started.wait(), TIMEOUT)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    with patch("core.services.memory_service.embed", new=fast_embed):
        report = await identity_service.sync(root)
    assert len(report["created"]) == 1
