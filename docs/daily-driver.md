# Daily Driver: Engram in Everyday Sessions

How engram integrates into daily Claude Code work. Setup instructions live
in `integrations/claude-code/README.md`; this section defines the
conventions.

## Tag conventions

| Tag | Meaning |
|-----|---------|
| `domain:<slug>` | Which project a memory belongs to (one per memory) |
| `project:<slug>` | Optional finer-grained scope within a domain |
| `type:project-status` | A full project-status snapshot (newest per domain is canonical) |
| `type:checkpoint` | A session delta: decisions, learnings, open threads |
| `type:note` | An explicit ad-hoc memory (`/engram store`) |

Domain resolution (hook and skill): `ENGRAM_DOMAIN` env var → `.engram`
marker (`domain=<slug>`, found by upward walk from cwd) → git root
directory name (a `.git` file or directory both count — worktrees have a
file) → cwd basename; slugs normalize to `[a-z0-9-]`.

**Trust note:** a repository-controlled `.engram` file selects which
domain is loaded into the session — review it when opening untrusted
repositories, and never let an untrusted project point at a sensitive
domain. The hook injects recalled memories with an explicit
untrusted-reference warning, sanitizes markup so content cannot escape the
context envelope, and excludes raw `ingested` document chunks from ambient
recall (they remain reachable via explicit search).

## The status snapshot contract

A `type:project-status` memory is always a **full snapshot**, never a
delta:

```markdown
# Status: <domain>
Goal: <one-line project goal>
State: <current state, 1-3 lines>
Recent: <progress since last snapshot>
Blockers: <blockers / open questions, or "none">
Next: <next actions>
Updated: <YYYY-MM-DD> | Evidence: <checkpoint memory id(s) or "manual">
```

Retrieval is deterministic, not semantic: latest snapshot via
`GET /api/memories/?tags=domain:<d>,type:project-status&limit=1` (or the
equivalent `list_recent_memories` call); recent **non-status, non-ingested**
activity via `tags=domain:<d>&exclude_tags=type:project-status,ingested&limit=5`.
Raw ingested document chunks are excluded from ambient recall for safety
(prompt-injection risk) and noise; they remain available through explicit
search.

## The daily loop

1. **Session start (ambient):** the SessionStart hook injects the latest
   status snapshot + recent memories for the repo's domain. Silent when
   engram is down or the domain is empty.
2. **Start of day:** `start_day` MCP prompt — cross-project briefing
   (discovers projects via `list_domains`).
3. **During work:** `/engram search <query>`, `/engram store <text>`;
   recall stays ambient.
4. **Project switch:** `switch_project` MCP prompt.
5. **End of a substantive session:** `/engram checkpoint` (or the
   `end_session` prompt) — drafts a checkpoint + updated full snapshot,
   stores only what you confirm. **Capture is manual and suggestion-first;
   nothing writes without confirmation.**
6. **Weekly:** `weekly_review` prompt — aggregates the week's checkpoints
   per project (time-bounded via `list_recent_memories(after=...)`) and
   proposes snapshot updates.

## If a memory is refused

Engram refuses text that looks like a key, token or password, and says which line.
Take the value out and write where it is kept instead ("the QA login is in
1Password"). Placeholders such as `<password>` are fine. To check what is already
stored, run `python manage.py scan_secrets`.

## Adoption tracking

Real-world usage is logged in `docs/adoption-log.md`. The Phase 12
(agent-scoping) project-model decision is gated on that log: meaningful use
across at least two projects confirmed by the human, or an explicit
"insufficient evidence — deferred" entry.

## Identity & onboarding

The AgentOS identity pillar. Identity lives as plain markdown in
`ENGRAM_IDENTITY_DIR` (default `~/.engram/identity/`) — make it a git
repository; it is the portable source of truth and survives switching
tools:

```
identity/
  identity.md          # who you are, preferences, house rules (your words)
  context/<topic>.md   # standing knowledge; topic slug [a-z0-9_-]
  projects/<domain>.md # canonical long-form project context; domain slug [a-z0-9-]
```

Setup: `python manage.py init_identity` scaffolds commented templates
(never overwrites; tooling never invents identity content — you write it),
then `python manage.py sync_identity` makes the files semantically
searchable in engram.

**Sync semantics:** deterministic per-file provenance
(`metadata.provenance = {system: identity_sync, key: identity:<path>,
sha256}`, queried by system+key with no recency limit). Unchanged files
skip; edited files update in place; deleted files are reported as orphans.
Deletion is host-admin-only: `--prune` removes orphans, and
`--repair-duplicates` collapses pre-existing duplicate rows (ordinary sync
skips such files and reports). Files over 262,144 bytes or not valid
UTF-8 are rejected per-file. **Identity content is embedded locally
only** — the cloud fallback is disabled for identity sync unless
`ENGRAM_IDENTITY_CLOUD_EMBED=true`.

**MCP resources (read-only):** `engram://identity`, `engram://context`,
`engram://context/{topic}`, `engram://projects`,
`engram://projects/{domain}` — served from disk at request time with slug
validation and path containment.

**Onboarding:** the `onboard_agent` MCP tool (args: `domain`,
`client_name`) returns one bounded document: your identity (trusted
instructions), the engram conventions, connection info
(`ENGRAM_PUBLIC_REST_URL` / `ENGRAM_PUBLIC_MCP_URL` — never secrets), and
per-domain project context + latest status + recent checkpoints (labeled
reference data, sanitized like ambient recall). The MCP `sync_identity`
tool is report-only.

**Tagteam boundary:** `python manage.py ingest_tagteam_cycles --repo
<path>` imports **approved** cycles from tagteam's rendered JSONL exports
(`docs/handoffs/*_rounds.jsonl`) as `type:cycle-summary` memories —
citable evidence for status proposals. The exports are refresh-able with
`tagteam cycle render --phase <phase> --type <plan|impl>`; tagteam's
database (`.tagteam/tagteam.db`) is the source of truth and is never
parsed; engram never writes tagteam state.

## Dashboard

With the stack running, open `http://localhost:8000/` (after
`npm run build` in `frontend/`) or run `npm run dev` there and open
`http://localhost:5173/`.

- **Projects** (home): latest status snapshot and checkpoint timeline per
  domain.
- **Identity:** view, edit and create the files in `ENGRAM_IDENTITY_DIR`.
  Saving takes effect for agents at once; press **Sync to search** to update
  semantic search. If a file changed on disk since you opened it, nothing is
  overwritten until you choose. Deleting files, pruning and repairing stay on
  the command line.
- **Settings:** agent-key details (never the key) and recent digests.

Symlinks inside the identity directory are listed but not opened. Where the
directory is mounted read-only, as in the production compose file, the page is
view-only.

**Who can use it:** the owner only, meaning the global `REST_API_KEY` or a
logged-in Django session (sign in at `/admin/`). Agent keys are refused. With no
`REST_API_KEY` set, development settings also accept requests made directly from
this machine; production settings never do.

Only one identity sync runs at a time per database. A second one, from the
dashboard, the CLI or MCP, stops and says so.

## Per-agent keys (agent-scoping)

Every agent/tool can hold its own `egk_…` key bound to a default domain
and an allowed-domain list (`python manage.py agent_keys create <name>
--default-domain <slug> [--allow <slug> ...]`). Enforcement is identical
on REST and MCP (one shared module, `core/services/scoping.py`): writes
inject the default domain or reject out-of-scope domains; reads default
to the key's default domain; formerly unscoped surfaces (list, detail,
stats, tags, get_memory, get_stats, list_domains) are filtered to the
key's allowed domains with 404-not-403 for invisible ids. The owner
surface (global key, dashboard) keeps full visibility. See the README
"Scoping memories across domains" section for the full contract.

## Automations

Scheduled upkeep runs through one command:

```bash
python manage.py maintenance            # decay recompute
python manage.py maintenance --digest   # decay + weekly digest (stored as
                                        # a type:digest memory, owner-only,
                                        # embedded locally)
```

**Host scheduling (recommended).** Crontab (WSL/Linux):

```cron
15 3 * * *  cd /path/to/engram && .venv/bin/python manage.py maintenance
30 3 * * 1  cd /path/to/engram && .venv/bin/python manage.py maintenance --digest
```

macOS launchd: create `~/Library/LaunchAgents/ai.engram.maintenance.plist`
with a `ProgramArguments` of the same command and a `StartCalendarInterval`
(daily 03:15), then `launchctl load` it.

**Compose scheduling (optional).** The prod stack ships a `scheduler`
service behind a profile — daily decay, digest on Mondays:

```bash
docker compose -f docker-compose.prod.yml --profile scheduler up -d
```

The command exits non-zero on failure so cron/launchd/compose logs surface
problems. Identity sync is deliberately NOT scheduled — the identity repo
is human-edited; syncing stays a deliberate action.
