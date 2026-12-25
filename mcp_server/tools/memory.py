import json
from uuid import UUID

import httpx

from asgiref.sync import sync_to_async

from core.localtime import local_iso
from core.models import Memory
from core.services import memory_service, scoping
from core.services.secret_scan import RETRY_RULE, SecretFound
from mcp_server.auth import current_agent
from mcp_server.server import mcp


async def _agent_blocked(uid) -> bool:
    """True when the current agent principal cannot see this memory.
    Owner/anonymous: never blocked. Raises ScopeError on revoked keys."""
    agent = await current_agent()
    if agent is None:
        return False
    return not await sync_to_async(scoping.allowed_queryset(agent).filter(pk=uid).exists)()


@mcp.tool()
async def store_memory(
    content: str,
    source: str = "mcp",
    tags: list[str] | None = None,
    importance: float = 0.5,
) -> str:
    """Store a new memory in the brain. Returns the memory ID."""
    try:
        tags = scoping.check_write_tags(await current_agent(), tags)
    except scoping.ScopeError as exc:
        return f"Scope error: {exc}"
    try:
        mem = await memory_service.create_memory(
            content=content,
            source=source,
            tags=tags,
            importance=importance,
        )
        return json.dumps({"id": str(mem.id), "status": "stored"})
    except SecretFound as exc:
        return f"{exc} {RETRY_RULE}"
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return "Embedding service unavailable. Please check Ollama is running."


@mcp.tool()
async def get_memory(memory_id: str) -> str:
    """Retrieve a specific memory by its UUID."""
    try:
        uid = UUID(memory_id)
    except ValueError:
        return "Invalid memory ID format."
    try:
        if await _agent_blocked(uid):
            return f"Memory {memory_id} not found."
    except scoping.ScopeError as exc:
        return f"Scope error: {exc}"
    try:
        mem = await memory_service.get_memory(uid)
        return json.dumps(
            {
                "id": str(mem.id),
                "content": mem.content,
                "source": mem.source,
                "tags": mem.tags,
                "metadata": mem.metadata,
                "importance": mem.importance,
                "access_count": mem.access_count,
                "created_at": local_iso(mem.created_at),
                "updated_at": local_iso(mem.updated_at),
            }
        )
    except Memory.DoesNotExist:
        return f"Memory {memory_id} not found."


@mcp.tool()
async def update_memory(
    memory_id: str,
    content: str | None = None,
    tags: list[str] | None = None,
    importance: float | None = None,
) -> str:
    """Update an existing memory. Only provided fields are changed.
    Updating content re-generates the embedding."""
    try:
        uid = UUID(memory_id)
    except ValueError:
        return "Invalid memory ID format."

    fields = {}
    if content is not None:
        fields["content"] = content
    if tags is not None:
        fields["tags"] = tags
    if importance is not None:
        fields["importance"] = importance

    if not fields:
        return "No fields to update."

    try:
        if await _agent_blocked(uid):
            return f"Memory {memory_id} not found."
        if "tags" in fields:
            fields["tags"] = scoping.check_write_tags(await current_agent(), fields["tags"])
    except scoping.ScopeError as exc:
        return f"Scope error: {exc}"

    try:
        mem = await memory_service.update_memory(uid, **fields)
        return json.dumps({"id": str(mem.id), "status": "updated"})
    except SecretFound as exc:
        return f"{exc} {RETRY_RULE}"
    except Memory.DoesNotExist:
        return f"Memory {memory_id} not found."
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return "Embedding service unavailable. Please check Ollama is running."


@mcp.tool()
async def delete_memory(memory_id: str) -> str:
    """Delete a memory by its UUID."""
    try:
        uid = UUID(memory_id)
    except ValueError:
        return "Invalid memory ID format."
    try:
        if await _agent_blocked(uid):
            return f"Memory {memory_id} not found."
    except scoping.ScopeError as exc:
        return f"Scope error: {exc}"
    try:
        await memory_service.delete_memory(uid)
        return f"Deleted memory {memory_id}."
    except Memory.DoesNotExist:
        return f"Memory {memory_id} not found."
