# Decision Log

This log tracks important decisions made during the project.

<!-- Add new decisions at the top in reverse chronological order -->

---

## 2026-12-24: Every value in a secrets command is refused

**Decision:** In `secrets set` and `secrets import`, only whole placeholders,
references and a few listed safe reads are allowed. Everything else is refused,
ordinary settings such as a port included. The rule applies to every project.

**Why:** Fly.io secrets must never be copied, from any environment. The command
says the value is a secret, and no value can be known to be harmless.

**Alternatives considered:** a list of allowed plain settings, and a list of
commands known to print literals (both were in earlier drafts; neither list can be
complete); rules for Northstar only (more settings to get wrong).

**Decided By:** Human (never copy Fly secrets); lead and reviewer (the rules)

**Phase:** 16, `docs/phases/fly-secrets.md`

---

## 2026-12-24: The server refuses secrets on every write path

**Decision:** Text that looks like a key, token or password is refused before it
is embedded or stored. There is no override and no redaction. Memories in the
Django admin are now view and delete only.

**Why:** Memories are read back by every connected agent, and embedding can fall
back to a cloud provider. Refusing keeps the rule simple, and a false alarm costs
one rewording. The admin saved around the service, so it skipped the check and
also left the search embedding stale.

**Alternatives considered:** redacting the value (hides a leak that needs a key
rotation); a scanning library (new dependency, and its generic rules were noisy
on our own docs).

**Decided By:** Human (block secrets); lead and reviewer (rules and admin change)

**Phase:** 15, `docs/phases/secret-blocking.md`

---

## 2026-12-24: The dashboard edits identity files, behind an owner-only guard

**Decision:** Identity files are editable from the dashboard. Every dashboard
endpoint is owner-only, and production stays read-only because its containers
mount the directory `:ro`. Saving a file and syncing it to search are separate
actions.

**Why:** Editing files outside the project was the main friction reported in
July. `identity.md` is served to agents as trusted instructions, so an open
endpoint would be a lasting prompt-injection path. Development CORS was narrowed
for the same reason.

**Decided By:** Human (editing); lead and reviewer (guard and sync lock)

**Phase:** 14, `docs/phases/status-dashboard.md`

---

## 2026-07-12: Project-model checkpoint — deferred (insufficient evidence)

**Decision:** Defer the soft-tags-vs-workspace-column decision. Soft `domain:` tags remain the project model. Per-agent authorization (Phase 12) proceeds independently.

**Context:** The roadmap gates this decision on daily-driver adoption evidence across >=2 projects (docs/adoption-log.md). The trial opened 2026-07-11; no such evidence can exist yet, and the gate's designed fallback is an explicit deferral rather than a decision without data.

**Revisit:** After the human records meaningful multi-project usage in the adoption log.

**Decided By:** Gate contract (roadmap Phase 12), recorded by lead; human may override at any time.

**Phase:** agent-scoping

---

## 2026-07-11: Deploy target — Mac now, Windows/WSL2 LAN as the intended personal deployment

**Decision:** Develop and verify on the Mac (native Ollama + Docker Postgres). Windows/WSL2 LAN hosting with GPU is the intended personal deployment, scheduled in the `automations-and-polish` phase after the daily workflow is proven.

**Context:** Revival of the project (see `SHARED_BRAIN_REVIVAL.md`). The Windows GPU box runs Ollama; the Mac is where daily development happens.

**Decided By:** Human (Jack), 2026-07-11; reframed per reviewer feedback to make WSL2 an explicit deliverable rather than optional.

**Phase:** Revival Roadmap (Phases 9, 13)

---

## 2026-07-11: Scoping — per-agent API keys + soft domain tags; project model left open

**Decision:** Add per-agent API keys with bound default domains (Phase 12 `agent-scoping`) on top of the existing soft `domain:<name>` tag convention. Whether soft tags remain the long-term *project* model is deliberately open: Phase 12 begins with a decision checkpoint on first-class projects/workspaces, informed by daily-driver usage.

**Alternatives Considered:** keep soft scoping only (leaves unscoped surfaces open); hard workspace column now (most migration work, likely overkill single-user); full agent-gate integration (heaviest; may dogfood later).

**Decided By:** Human (Jack) for the auth approach; project-model checkpoint added per reviewer (codex) feedback.

**Phase:** Revival Roadmap (Phase 12)

---

## 2026-07-11: PyPI deprioritized — source/Docker is the supported install path

**Decision:** Do not invest in fixing the `engram-semantic` wheel (no `manage.py`, no console script, no frontend). Document source+Docker as the supported path; the wheel remains useful as a library only. Revisit if the project goes public-facing.

**Decided By:** Human (Jack), 2026-07-11.

**Phase:** Revival Roadmap (Phase 9 doc corrections)

---

## 2026-07-11: Daily usage model — ambient recall, suggestion-first capture

**Decision:** Engram integrates into daily Claude Code work via hooks: automatic recall at session start; session-end capture proposes a checkpoint/status update for confirmation before writing (automatic writes become an end-state capability once trust is established). Canonical identity/project context is exposed as read-only MCP resources; recurring workflows (start-day, switch-project, end-session, weekly-review) as MCP prompts; tools remain for search and writes. Core direction: per-project status/context tracking with a propose→confirm→record workflow; tagteam stays the handoff/review engine and feeds approved cycle summaries into engram at a defined boundary.

**Decided By:** Human (Jack) chose ambient hooks; suggestion-first staging, MCP resources/prompts, and the project-status direction added per reviewer (codex) feedback.

**Phase:** Revival Roadmap (Phases 10, 11)

---

## 2026-03-03: Use Django + DRF instead of FastAPI

**Decision:** Use Django with Django REST Framework as the backend instead of FastAPI/Streamlit.

**Context:** The original prototype used a flat FastMCP + Supabase architecture. The new plan needs a structured backend with ORM, migrations, admin interface, and a service layer shared between MCP and REST API.

**Alternatives Considered:**
- FastAPI: Lighter weight, async-native, but lacks built-in ORM, migrations, admin. Would need SQLAlchemy + Alembic + manual wiring.
- Django + DRF: Full-featured ORM, migrations, admin, auth system, battle-tested ecosystem. Slightly more boilerplate but much more structured for a growing project.

**Rationale:** Django's ORM with pgvector support (`django-pgvector`), built-in migrations, and admin interface reduce the amount of infrastructure code needed. DRF provides serialization, viewsets, and auto-generated OpenAPI docs. The service layer pattern cleanly separates business logic from both the MCP server and REST API.

**Decided By:** Consensus (planning phase)

**Phase:** Architecture / Phase 1

**Follow-ups:**
- MCP server runs as a separate process but imports Django's service layer via `django.setup()`

---

## 2026-03-03: Use Ollama local-first with nomic-embed-text (768 dimensions)

**Decision:** Use Ollama with `nomic-embed-text` as the primary embedding provider, with OpenRouter as a fallback.

**Context:** The original prototype used OpenRouter's cloud API for embeddings. The new plan prioritizes privacy and local-first operation.

**Alternatives Considered:**
- OpenRouter/OpenAI cloud embeddings: Higher quality models available, but data leaves the network. Cost scales with usage.
- Ollama local (`nomic-embed-text`, 768-dim): Free, private, fast with GPU. Quality is sufficient for personal knowledge management.
- Sentence-transformers: Good quality, but requires more Python dependency management vs. Ollama's single binary.

**Rationale:** Ollama provides a clean HTTP API, easy model management, and GPU acceleration. `nomic-embed-text` at 768 dimensions offers a good balance of quality and performance. OpenRouter fallback ensures the system works even when Ollama is unavailable.

**Decided By:** Consensus (planning phase)

**Phase:** Architecture / Phase 2

**Follow-ups:**
- Embedding provider abstraction allows swapping providers without code changes
- Vector dimension (768) is configured centrally in Django settings

---

## 2026-03-03: Replace Supabase with local PostgreSQL + pgvector

**Decision:** Replace Supabase cloud database with a local PostgreSQL 16 + pgvector instance running in Docker.

**Context:** The original prototype used Supabase for storage and vector search. The new plan requires full data ownership and LAN-only access.

**Alternatives Considered:**
- Supabase: Easy setup, managed infrastructure, but data lives on external servers. Free tier has 500MB limit.
- Local PostgreSQL + pgvector: Full control, no data egress, no size limits. Requires Docker setup.
- SQLite + sqlite-vss: Simpler, single-file, but limited concurrent access and fewer indexing options.
- Dedicated vector DB (Qdrant, Milvus): Purpose-built for vectors but adds another service. PostgreSQL handles both relational and vector data in one place.

**Rationale:** PostgreSQL + pgvector keeps everything in one database with mature tooling, ACID transactions, and full SQL capabilities. HNSW indexing provides fast approximate nearest neighbor search. Docker makes it reproducible across dev (macOS) and prod (Windows/WSL).

**Decided By:** Consensus (planning phase)

**Phase:** Architecture / Phase 1

**Follow-ups:**
- Docker Compose manages PostgreSQL + pgvector container
- Schema includes tsvector column for hybrid BM25 search alongside vector search

---

## 2026-03-03: Hybrid search with Reciprocal Rank Fusion (RRF)

**Decision:** Implement hybrid search combining pgvector cosine similarity with PostgreSQL full-text search (BM25), merged using Reciprocal Rank Fusion.

**Context:** Pure vector search misses exact keyword matches; pure keyword search misses semantic similarity. Hybrid search combines both strengths.

**Alternatives Considered:**
- Vector-only search: Simple, but misses exact keyword/acronym matches.
- Keyword-only search: Fast, but misses semantic similarity.
- Hybrid with simple score averaging: Doesn't account for rank ordering well.
- Hybrid with RRF: Rank-based fusion that works well even when score scales differ between methods.

**Rationale:** RRF is a proven fusion method that doesn't require score normalization. It combines ranked lists by `1/(k+rank)` weighting, naturally handling the different score scales of cosine similarity and BM25. A configurable weight slider lets users adjust the vector/keyword balance.

**Decided By:** Consensus (planning phase)

**Phase:** Phase 2

**Follow-ups:**
- Search service implements both retrieval methods and RRF fusion
- React dashboard exposes a weight slider for vector vs. keyword balance

---

## 2026-03-03: MCP server as separate process sharing Django service layer

**Decision:** Run the FastMCP server as a separate process that imports and uses Django's service layer, rather than embedding it in Django or duplicating logic.

**Context:** The MCP server needs to expose tools to AI clients, while the REST API serves the dashboard. Both need identical business logic.

**Alternatives Considered:**
- Embed MCP in Django (e.g., as middleware): Tight coupling, conflicts between Django's request/response cycle and MCP's streaming protocol.
- Duplicate logic in MCP server: Simple but creates maintenance burden and divergence risk.
- Shared service layer: MCP process calls `django.setup()` to access models and services. Both interfaces use the same code.

**Rationale:** A shared service layer ensures consistent behavior between MCP and REST endpoints. The MCP server initializes Django's ORM without running the full web server, keeping the processes independent but logic-unified.

**Decided By:** Consensus (planning phase)

**Phase:** Architecture / Phase 3

**Follow-ups:**
- `mcp_server/server.py` calls `django.setup()` at startup
- All business logic lives in `core/services/`, never in views or MCP tools directly

---

## 2026-03-03: React + Vite + Tailwind for dashboard (replacing Streamlit)

**Decision:** Use React + TypeScript + Vite + Tailwind CSS for the dashboard instead of Streamlit.

**Context:** The original plan mentioned Streamlit for the dashboard. The new plan requires interactive visualizations (D3.js knowledge graph), complex filtering UI, and production-quality frontend.

**Alternatives Considered:**
- Streamlit: Rapid prototyping, Python-only, but limited interactivity and hard to customize.
- React + Vite: Full control over UI, rich ecosystem (D3.js, Tailwind), production-ready builds. More setup but much more capable.
- Django templates + HTMX: Server-rendered, simpler, but limited for complex interactive visualizations.

**Rationale:** The knowledge graph, analytics charts, and interactive search interface require a proper SPA framework. React + Vite provides fast dev iteration, TypeScript ensures type safety, and Tailwind enables rapid styling. Django serves the built frontend in production.

**Decided By:** Consensus (planning phase)

**Phase:** Phase 5

**Follow-ups:**
- `frontend/` directory with Vite project
- Django serves built static files in production
- CORS configuration for dev server proxy
