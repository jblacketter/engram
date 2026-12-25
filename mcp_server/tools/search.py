import json
from datetime import datetime
from decimal import Decimal
from uuid import UUID

import httpx
from django.utils import timezone

from core.localtime import local_iso
from core.models import Memory
from core.services import memory_service, scoping, search_service
from mcp_server.auth import current_agent
from mcp_server.server import mcp


def _serialize_results(results: list[dict]) -> str:
    """Serialize search results to JSON, handling datetime, UUID, and Decimal objects."""
    for r in results:
        for key, value in r.items():
            if isinstance(value, UUID):
                r[key] = str(value)
            elif isinstance(value, datetime):
                r[key] = local_iso(value)
            elif isinstance(value, Decimal):
                r[key] = float(value)
    return json.dumps(results, indent=2)


@mcp.tool()
async def search_brain(
    query: str,
    limit: int = 10,
    tags: list[str] | None = None,
    source: str | None = None,
    semantic_weight: float = 0.5,
) -> str:
    """Search the brain using hybrid semantic + keyword search.

    semantic_weight controls the blend: 0.0 = pure keyword, 1.0 = pure semantic,
    0.5 = balanced (default). Returns ranked results with relevance scores."""
    try:
        tags = scoping.constrain_read_tags(await current_agent(), tags) or None
    except scoping.ScopeError as exc:
        return f"Scope error: {exc}"
    try:
        results = await search_service.search(
            query=query,
            limit=limit,
            tags=tags,
            source=source,
            semantic_weight=semantic_weight,
        )
        if not results:
            return "No matching memories found."
        return _serialize_results(results)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return "Embedding service unavailable. Please check Ollama is running."


@mcp.tool()
async def find_related(
    memory_id: str,
    limit: int = 5,
    tags: list[str] | None = None,
    source: str | None = None,
) -> str:
    """Find memories related to a specific memory. Uses the memory's content
    as a search query with pure semantic search (weight=1.0).

    Optional `tags` and `source` filters scope results — see the README
    section "Scoping memories across domains"."""
    try:
        uid = UUID(memory_id)
    except ValueError:
        return "Invalid memory ID format."
    try:
        agent = await current_agent()
        if agent is not None:
            from asgiref.sync import sync_to_async

            seed_visible = await sync_to_async(
                scoping.allowed_queryset(agent).filter(pk=uid).exists
            )()
            if not seed_visible:
                return f"Memory {memory_id} not found."
        tags = scoping.constrain_read_tags(agent, tags) or None
    except scoping.ScopeError as exc:
        return f"Scope error: {exc}"
    try:
        mem = await memory_service.get_memory(uid)
    except Memory.DoesNotExist:
        return f"Memory {memory_id} not found."

    try:
        results = await search_service.search(
            query=mem.content,
            limit=limit + 1,  # fetch extra to exclude self
            tags=tags,
            source=source,
            semantic_weight=1.0,
        )
        # Exclude the source memory from results
        results = [r for r in results if str(r["id"]) != memory_id][:limit]
        if not results:
            return "No related memories found."
        return _serialize_results(results)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return "Embedding service unavailable. Please check Ollama is running."


@mcp.tool()
async def list_recent_memories(
    limit: int = 20,
    source: str | None = None,
    tags: list[str] | None = None,
    after: str | None = None,
) -> str:
    """List the most recently created memories, optionally filtered by source
    and/or tags — see the README section "Scoping memories across domains".
    `after` is an ISO 8601 date or datetime; only memories created at or
    after it are returned (use it for time-bounded reviews)."""
    after_dt = None
    if after:
        try:
            after_dt = datetime.fromisoformat(after)
        except ValueError:
            return f"Invalid 'after' value: {after!r}. Use ISO 8601, e.g. 2026-07-04."
        if after_dt.tzinfo is None:
            after_dt = timezone.make_aware(after_dt)
    try:
        tags = scoping.constrain_read_tags(await current_agent(), tags) or None
    except scoping.ScopeError as exc:
        return f"Scope error: {exc}"
    memories = await memory_service.list_recent(
        limit=limit, source=source, tags=tags, after=after_dt
    )
    if not memories:
        return "No memories found."
    data = [
        {
            "id": str(m.id),
            "content": m.content,
            "source": m.source,
            "tags": m.tags,
            "importance": m.importance,
            "created_at": local_iso(m.created_at),
        }
        for m in memories
    ]
    return json.dumps(data, indent=2)
