# Phase: Status Dashboard

## Summary

Surface the agent-OS layer in the existing React dashboard, and let the
owner edit identity files there. Today the dashboard shows raw memories
and analytics only; project status, checkpoints, identity files, agent keys
and digests need curl, MCP tools or a text editor outside the project.

Arbiter decision (2026-12-24): the dashboard edits identity files, not just
displays them, falling back to read-only only where editing causes problems.
Planning found one such place (the production containers, see Scope 3) and
one hazard that needs a guard (see Security).

## Scope

1. **Projects page (new landing page, `/`).** One card per domain: latest
   `type:project-status` snapshot, last activity, memory and checkpoint
   counts. Opening a card (`/projects/:domain`) shows the full snapshot and
   a checkpoint timeline (newest 20). The current memories page moves
   unchanged to `/memories`.
2. **Identity page (`/identity`).** Lists `identity.md`, `context/*.md` and
   `projects/*.md` with each file's sync state: `synced`, `changed`,
   `not_synced`, `duplicate`, `rejected` or `linked` (a symlink: listed by
   name only). View, edit and create files in a plain textarea.
   - Saving writes the file. It takes effect for `onboard_agent` and MCP
     resources immediately, because both read from disk.
   - Semantic search updates only on an explicit **Sync** button, which runs
     the existing `identity_service.sync(prune=False,
     repair_duplicates=False)`. Syncing stays a deliberate action.
   - If the directory is not in a git repository, the page says edits
     have no history. It does not run git.
3. **Read-only where the directory is not writable.** Production compose
   mounts identity `:ro` by contract, and that does not change. The API
   reports `writable: false`, the page hides editing and says why, and a
   write attempt returns 409. Sync still works there.
4. **Agents and digests (on `/settings`).** Agent keys: name, default and
   allowed domains, active, created, last used. Never the hash. The latest
   five `type:digest` memories.

Out of scope: deleting or renaming files; creating or revoking agent keys
(stays in the CLI, where the secret is shown once); running git; markdown
preview or an editor library; login UI; schema changes or migrations; any
new runtime dependency; moving the identity directory. `docs/adoption-log.md`
is not surfaced: it is a hand-written log, and the per-domain counts supply
the usage evidence its gate needs.

## Security

`identity.md` is returned verbatim to agents as the user's *trusted
instructions*. Write access to it is therefore a persistent prompt-injection
path, and the current dev defaults would expose it: with `REST_API_KEY`
empty, permissions are `AllowAny`, `ALLOWED_HOSTS` is `*`, and
`CORS_ALLOW_ALL_ORIGINS` is true. Any website open in the user's browser
could call a naive endpoint.

**`OwnerOnly` permission, set explicitly on every view in this phase, reads
included:**

| Caller | Result |
|---|---|
| Any `AgentKey` principal, whatever its domains | 403 |
| Global `REST_API_KEY` bearer | allowed |
| Django session user | allowed; DRF enforces CSRF on writes |
| Anonymous, `REST_API_KEY` set | denied |
| Anonymous, `REST_API_KEY` empty, production settings | denied |
| Anonymous, `REST_API_KEY` empty, development settings | allowed only if all three loopback checks pass |

Loopback checks: `REMOTE_ADDR` is loopback; the `Host` name is `localhost`,
`127.0.0.1` or `[::1]` (blocks DNS rebinding); and `Origin`, when present,
equals the request's own origin or is listed in `DASHBOARD_DEV_ORIGINS`
(default: the two Vite dev origins on port 5173). `X-Forwarded-For` is never
consulted.

The anonymous fallback is gated by its own setting,
`DASHBOARD_ALLOW_ANONYMOUS_LOOPBACK`: `False` in `settings/base.py`, `True`
only in `settings/development.py`, and not readable from the environment. A
reverse proxy on the same host is itself loopback, so the address check alone
must never be what protects a deployment.

`settings/development.py` also replaces `CORS_ALLOW_ALL_ORIGINS` with
`CORS_ALLOWED_ORIGINS = DASHBOARD_DEV_ORIGINS`. The Vite dev server proxies
`/api`, so the dashboard does not depend on the open setting. This narrows
the existing memory endpoints too. Their permissions are otherwise unchanged.

Residual risk, accepted: a process already running as the user can call the
API, but it can also edit the files directly.

## Technical Approach

**Path rules, shared by GET and PUT.** `safe_read` checks containment only, so
on its own it would serve any file under the root, `.git/config` included. Both
file endpoints therefore go through one helper, `resolve_dashboard_path(root,
relpath)`:

- `relpath` must be `identity.md`, `context/<topic>.md` or
  `projects/<domain>.md`, matched in full against the existing slug patterns
  (`fullmatch`, since `$` would accept a trailing newline). Otherwise 400.
- No symlinks below the root: if the subdirectory or the file is a symlink,
  refuse, even when it resolves inside the root. Otherwise an allowed name such
  as `context/notes.md` could alias `.git/config`. The subdirectory and
  then the file are opened with `O_NOFOLLOW`, the file relative to the directory's
  descriptor, so a link swapped in after the check fails too. The root itself
  may be a symlink; that is the owner's configuration.
- The listing shows a symlinked file as `linked`, with no content, hash or
  target path. A symlinked `context/` or `projects/` directory is reported as
  linked and not enumerated.

The new endpoints call `read_dashboard_file`, which applies this helper and then
the same size and UTF-8 limits as the existing bounded read. `safe_read`, `scan_files`, and so MCP resources,
onboarding and sync, keep their current containment-only symlink behavior;
changing it could orphan rows users already have.

**File writes** live in `core/services/identity_service.py` as
`safe_write(root, relpath, content, base_sha256)`, next to `safe_read`:

- Path rules are the shared ones above. Enforces the existing 262,144-byte
  UTF-8 limit before touching disk.
- **No silent overwrites.** The client sends the sha256 it loaded. If the
  file on disk differs, return 409 and leave it untouched. A null
  `base_sha256` means create, and 409s if the file exists.
- Holds an exclusive `flock` on the root directory across compare and
  replace, so two dashboard saves cannot interleave. Writes a temp file in
  the same directory, fsyncs, then `os.replace`, preserving file mode.
- Known limit: an external editor saving in the instant between compare and
  replace is not detected, because editors do not take the lock.

**Sync state** comes from a read-only `sync_states(root)` in the same module,
comparing each file's sha256 to `metadata.provenance` with the same
(system, key) filter `sync` uses.

**Sync serialization.** `sync` looks up a row, then awaits the embedding and the
insert, so two overlapping runs can both see no row and create duplicates. The
lock goes inside `identity_service.sync` itself, so the API, the
`sync_identity` command and the MCP tool are all covered, prune and repair
included:

- Take `pg_try_advisory_xact_lock` with a fixed key, in a transaction on a
  **dedicated** connection (`connection.copy()`) held for the whole run and
  closed in `finally`. The work itself stays on the normal connection.
- A dedicated connection matters: advisory locks are re-entrant within one
  session, and overlapping MCP calls share a connection. A transaction-level
  lock also holds behind a transaction-mode pooler, and a crash releases it.
- The lock lives in Postgres, so it works across workers, containers and hosts
  sharing the database, and needs no writable identity mount.
- It never waits. The loser does no work and raises `IdentitySyncBusy`:
  the API returns 409 `sync_busy` and the page offers a retry; the command
  prints the reason and exits 1; the MCP tool returns a plain "sync already
  running" message.
- Known limit: if the lock connection drops mid-run (for example an
  `idle_in_transaction_session_timeout`), the lock is lost early. Any resulting
  duplicates are still reported and repairable with `--repair-duplicates`.

**API** (new module `api/dashboard_views.py`, thin over services):

| Method and path | Purpose |
|---|---|
| `GET /api/projects/` | domain summaries |
| `GET /api/projects/<domain>/` | snapshot and checkpoints |
| `GET /api/identity/` | file list, sync states, `writable`, `in_git` |
| `GET /api/identity/file/?path=` | content and sha256 |
| `PUT /api/identity/file/` | `{path, content, base_sha256}` |
| `POST /api/identity/sync/` | run ordinary sync, return its report |
| `GET /api/agent-keys/` | key metadata |
| `GET /api/digests/` | latest five digests |

Errors: 400 invalid path or content, 404 missing or symlinked, 409 with a
`code` of `conflict`, `read_only` or `sync_busy`, so the page can tell them apart.
Sync per-file failures (for example Ollama down) come back in the report, so
the page shows them; saving never depends on embeddings. Existing read and
write throttles apply.

**Projects** come from a new `core/services/project_service.py` that
aggregates in one pass over `(tags, created_at)`, as the stats view does. No
index work without a measurement. The MCP `list_domains` tool is left alone.

**Frontend** uses the existing React Query, Tailwind and `api` client. All
stored content renders as plain text, never as HTML. The API client gains an
error type carrying the HTTP status and `code`, so a conflict can be handled: the page keeps
the user's draft, shows the version on disk, and makes them choose. Leaving
with unsaved edits asks for confirmation.

## Files

- New: `api/dashboard_views.py`, `api/permissions.py`,
  `core/services/project_service.py`
- New: `frontend/src/pages/{ProjectsPage,ProjectPage,IdentityPage}.tsx`
- New: `tests/test_dashboard_api.py`, `tests/test_identity_write.py`,
  `tests/test_project_service.py`, frontend tests for the new pages
- New: `tests/test_identity_sync_lock.py`
- Changed: `core/management/commands/sync_identity.py`,
  `mcp_server/tools/onboard.py` (busy handling only)
- Changed: `core/services/identity_service.py`, `api/urls.py`,
  `engram/settings/base.py`, `engram/settings/development.py`, `.env.example`
- Changed: `frontend/src/{App.tsx,components/Layout.tsx,api/client.ts,types/index.ts,pages/SettingsPage.tsx}`
- Changed: `.github/workflows/ci.yml` (add a frontend job: `npm ci`,
  `npm test`, `npm run build`; CI does not run the frontend today)
- Docs: `docs/daily-driver.md`, `README.md`, `RESUME.md`, `docs/roadmap.md`

## Success Criteria

1. **Guard:** tests cover every row of the caller table on every new route,
   plus foreign `Origin`, foreign `Host`, non-loopback address and a spoofed
   `X-Forwarded-For`. An anonymous loopback request with the production value of
   the setting is denied. A route-enumeration test fails if a view in
   `dashboard_views` lacks `OwnerOnly`.
2. **Reads:** GET refuses `.git/config`, an unrelated file in the root, an
   unrelated file in `context/`, traversal, absolute paths, a trailing newline,
   a symlinked file whose target is inside the root, one whose target is
   outside, and a symlinked subdirectory. No refusal leaks content or target.
3. **Writes:** tests cover create, edit, stale sha, create over existing,
   traversal, trailing newline, bad slug, symlinked file and directory,
   exactly 262,144 bytes and one more, non-writable root, and two concurrent
   saves (exactly one wins). Every refusal leaves the file byte-identical.
4. **Sync state:** all six states tested. Saving creates or changes no
   `Memory` row. Sync from the API never deletes a row.
5. **Sync overlap:** against real Postgres, with the embedding call held open
   for an initially unsynced file, a second sync from another thread is refused
   as busy and exactly one row exists afterwards. The same is tested for two
   overlapping coroutines in one event loop (the MCP case). The lock is free
   again after success and after an exception. All three callers' busy output
   is tested.
6. **Secrets:** the agent-key response contains no key hash (asserted).
7. **Frontend:** tests cover save, 409 with the draft kept, read-only mode
   and script-like content shown as text. The production build passes.
8. **Live on the Mac, evidence transcribed:** against a temporary
   `ENGRAM_IDENTITY_DIR` **and** a separate, freshly migrated database
   (`POSTGRES_DB=engram_live_check`, set for both the API and MCP processes and
   dropped afterwards). Both are needed: provenance keys hold only relative
   paths, so a temporary `identity.md` synced into the real database would
   overwrite the real synced memory. Then edit `identity.md` in the browser and see
   `onboard_agent` return the new text; sync, then find it by search; and a
   request with a foreign `Origin` gets 403. Neither the real
   identity files nor the real database is touched.
9. One full backend suite run on record, ruff clean, CI green.

## Closeout (2026-12-24)

Approved by codex at plan round 2 and implementation round 2.

- Criteria 1 to 8 met. For criterion 9, the suite on record is 695 backend and
  21 frontend tests passing with ruff clean; hosted CI, including the new
  frontend job, had not run when this was written.
- The live check ran on round 1 and was not repeated for the round 2 fixes,
  which have regression tests.
- Not tested: a real container `:ro` mount (directory permissions stood in for
  it) and the Vite dev server in a browser.
- Found, not fixed: `POST /api/search/` returns `tags` split into characters and
  `metadata` as a string. It predates this phase.

```
Phase report: status-dashboard | plan approved r2 · impl approved r2
  plan   2 rounds · 1 change request · 0 bounces
  impl   2 rounds · 1 change request · 0 bounces
  time   start→approve 17m 04s · implementation before first submit 12m 22s
         lead 2m 59s (2 spans, 2 unknown) · reviewer 1m 42s (4 spans)  (elapsed; includes relay wait)
  usage  no usage rows stored under this phase
  turns  matched 0 of 8 · no token data 0 · unmatched 6 · unknown 2
```
