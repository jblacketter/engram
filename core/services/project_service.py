"""Per-project summaries for the dashboard (Phase 14)."""

from core.models import Memory
from core.services.scoping import DOMAIN_TAG_PREFIX

STATUS_TAG = "type:project-status"
CHECKPOINT_TAG = "type:checkpoint"
CHECKPOINT_LIMIT = 20


def list_projects() -> list[dict]:
    """One summary per domain, most recently active first."""
    projects: dict[str, dict] = {}
    rows = Memory.objects.order_by("-created_at").values_list("id", "tags", "created_at")
    for pk, tags, created_at in rows:
        if not isinstance(tags, list):
            continue
        domains = {
            t[len(DOMAIN_TAG_PREFIX) :]
            for t in tags
            if isinstance(t, str) and t.startswith(DOMAIN_TAG_PREFIX)
        }
        for domain in domains - {""}:
            # Rows arrive newest first, so the first one seen is the latest.
            project = projects.setdefault(
                domain,
                {
                    "domain": domain,
                    "memory_count": 0,
                    "checkpoint_count": 0,
                    "last_activity": created_at,
                    "status": None,
                },
            )
            project["memory_count"] += 1
            if CHECKPOINT_TAG in tags:
                project["checkpoint_count"] += 1
            if STATUS_TAG in tags and project["status"] is None:
                project["status"] = pk

    snapshots = Memory.objects.in_bulk(
        [p["status"] for p in projects.values() if p["status"] is not None]
    )
    for project in projects.values():
        project["status"] = _entry(snapshots.get(project["status"]))
    return list(projects.values())


def get_project(domain: str) -> dict | None:
    """Latest snapshot and newest checkpoints, or None for an unknown domain."""
    memories = Memory.objects.filter(tags__contains=[f"{DOMAIN_TAG_PREFIX}{domain}"]).order_by(
        "-created_at"
    )
    if not memories.exists():
        return None
    checkpoints = memories.filter(tags__contains=[CHECKPOINT_TAG])
    return {
        "domain": domain,
        "status": _entry(memories.filter(tags__contains=[STATUS_TAG]).first()),
        "checkpoint_count": checkpoints.count(),
        "checkpoints": [_entry(m) for m in checkpoints[:CHECKPOINT_LIMIT]],
    }


def _entry(memory: Memory | None) -> dict | None:
    if memory is None:
        return None
    return {"id": memory.id, "content": memory.content, "created_at": memory.created_at}
