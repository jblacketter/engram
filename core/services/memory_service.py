import logging
from datetime import datetime, timezone
from uuid import UUID

from asgiref.sync import sync_to_async
from django.conf import settings
from django.db.models import F

from core.models import Memory
from core.services import secret_scan
from embeddings.registry import embed

logger = logging.getLogger(__name__)

CHECKED_FIELDS = ("content", "source", "tags", "metadata")


async def create_memory(
    content: str,
    source: str = "manual",
    tags: list[str] | None = None,
    metadata: dict | None = None,
    importance: float = 0.5,
    allow_cloud_fallback: bool = True,
) -> Memory:
    """Store a memory. Raises SecretFound, before embedding, if any part of it
    looks like a secret: embedding can fall back to a cloud provider."""
    secret_scan.check({"content": content, "source": source, "tags": tags, "metadata": metadata})
    vector = await embed(content, allow_cloud_fallback=allow_cloud_fallback)
    memory = await sync_to_async(Memory.objects.create)(
        content=content,
        embedding=vector,
        source=source,
        tags=tags or [],
        metadata=metadata or {},
        importance=importance,
    )

    if getattr(settings, "AUTO_ENRICH_ON_CREATE", False):
        from intelligence.auto_tagger import enrich_tags
        from intelligence.entity_extractor import enrich_entities

        # The memory is already stored, and one failing must not skip the other
        for enrich in (enrich_tags, enrich_entities):
            try:
                await enrich(memory.id)
            except secret_scan.SecretFound as exc:
                logger.warning("Auto-enrichment blocked for memory %s: %s", memory.id, exc)
            except Exception:
                logger.warning("Auto-enrichment failed for memory %s", memory.id, exc_info=True)

    return memory


async def get_memory(memory_id: UUID) -> Memory:
    """Retrieve a memory and atomically increment access_count."""
    await sync_to_async(Memory.objects.filter(pk=memory_id).update)(
        access_count=F("access_count") + 1, last_accessed=datetime.now(timezone.utc)
    )
    return await sync_to_async(Memory.objects.get)(pk=memory_id)


async def update_memory(memory_id: UUID, allow_cloud_fallback: bool = True, **fields) -> Memory:
    """Update a memory. Re-embeds if content changes.

    Embedding happens before any field is written, so an embed failure
    (including a disabled cloud fallback) leaves the memory unchanged. Only the
    fields being changed are checked for secrets, so an older memory that holds
    one can still be re-scored or cleaned up.
    """
    secret_scan.check({name: fields[name] for name in CHECKED_FIELDS if name in fields})
    memory = await sync_to_async(Memory.objects.get)(pk=memory_id)

    if "content" in fields:
        fields["embedding"] = await embed(
            fields["content"], allow_cloud_fallback=allow_cloud_fallback
        )

    for attr, value in fields.items():
        setattr(memory, attr, value)

    await sync_to_async(memory.save)()
    return memory


async def delete_memory(memory_id: UUID) -> None:
    count, _ = await sync_to_async(Memory.objects.filter(pk=memory_id).delete)()
    if count == 0:
        raise Memory.DoesNotExist


async def list_recent(
    limit: int = 20,
    source: str | None = None,
    tags: list[str] | None = None,
    exclude_tags: list[str] | None = None,
    after: datetime | None = None,
) -> list[Memory]:
    qs = Memory.objects.order_by("-created_at")
    if source is not None:
        qs = qs.filter(source=source)
    if tags:
        # All-of semantics matching build_hybrid_query (jsonb @> operator)
        qs = qs.filter(tags__contains=tags)
    if exclude_tags:
        # Any-of exclusion: a memory carrying any excluded tag is omitted
        for tag in exclude_tags:
            qs = qs.exclude(tags__contains=[tag])
    if after is not None:
        qs = qs.filter(created_at__gte=after)
    return await sync_to_async(list)(qs[:limit])
