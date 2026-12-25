# Phase: Secret Blocking

## Summary

Engram stores whatever it is given. Fourteen projects now write to one server,
and client work may follow, so a key or password pasted into a checkpoint would
be saved, embedded, recalled into later sessions and copied into every backup.

This phase makes the server refuse any memory that contains something that
looks like a secret. It checks before embedding, on every write path, and says
which rule matched and where, without repeating the value.

Arbiter rule (2026-12-24): no keys, secrets or passwords in engram.

## Scope

1. **Detector: `core/services/secret_scan.py`.** Standard library only.
   `find_secrets(text) -> list[Finding(rule, line)]`; a finding never holds the
   matched text. Rules:

   | Group | Matches |
   |---|---|
   | Private keys | PEM `BEGIN ... PRIVATE KEY` blocks |
   | Provider tokens | AWS, GitHub, GitLab, Slack (tokens and webhook URLs), OpenAI, Anthropic, Google, Stripe, SendGrid, npm, PyPI, Hugging Face, Atlassian, Tailscale, and engram's own `egk_` keys, by their fixed prefix and length |
   | JWT | three base64url segments, the first starting `eyJ` |
   | URL credentials | `scheme://user:password@host` |
   | Auth headers | `Authorization: Bearer` or `Basic` with a real value |
   | Assignments | `password`, `passwd`, `pwd`, `secret`, `token`, `api_key`, `AccountKey` and similar names, then `:` or `=`, then a value of 8+ characters containing a digit |

   Assignments and URL credentials ignore placeholders: `<...>`, `${...}`,
   `$NAME`, `{{...}}`, runs of `*` or `x`, and code that reads a setting
   (`os.environ[...]`, `process.env.X`).

2. **Enforcement: `memory_service.create_memory` and `update_memory`.** Both
   check content, source, tags and metadata before `embed()`, because embedding
   can fall back to a cloud provider. Metadata is checked recursively, keys
   included, and `{"password": "..."}` counts as an assignment. An update checks
   only the fields it changes, so an older memory can still be re-scored,
   retagged or cleaned. A match raises `SecretFound(ValueError)`.

3. **Ingestion checks the whole document first.** Files, URLs and Obsidian notes
   are chunked, and a chunk boundary can cut a key in two. Each path checks the
   full text, its metadata and every chunk before creating the first memory. A
   blocked document leaves nothing behind. In a batch or a vault, the other
   documents still go in.

4. **Django admin.** `MemoryAdmin` saves the model directly and skips the
   service. Its form runs the same check and shows a normal field error.

5. **What callers see.**
   - REST: 400 with `code: "secret_detected"` and
     `error: "Blocked: content line 3 looks like a GitHub token. Remove it and try again."`
   - MCP: the same sentence as the tool result, plus an instruction not to
     encode, split or disguise the value.
   - tagteam and identity sync: an entry in the existing `errors` report. The
     existing row is untouched.
   - Server log: one warning with rule names only.

6. **`manage.py scan_secrets`.** Read-only. Lists memory IDs, fields, lines and
   rules for rows already stored, never values. Exits 1 when it finds any. Run it
   after deploying, and whenever rules change.

7. **`/engram` skill and docs.** The skill leaves secrets out of drafts and, when
   blocked, shows the reason and asks. README and `daily-driver.md` say what is
   caught and what is not.

Out of scope: customer PII and per-project rules (the Northstar phase, still to
be discussed); redacting instead of refusing; an override or off switch;
scanning search queries, which are not stored; blocking dashboard edits to
identity files on disk (syncing them is blocked); new dependencies; migrations.

## Decisions

- **Refuse, don't redact.** Redaction hides the mistake and leaves a memory that
  looks complete. A refusal gets the text fixed while the author is there.
- **No override.** An agent that can pass `force=true` eventually will. If a rule
  is wrong, the fix is a rule change with a test.
- **Own rules, not a dependency.** `detect-secrets` is built around files and
  baselines, and its entropy checks are noisy on prose. `gitleaks` is a separate
  binary in each image. Fixed prefixes plus one assignment rule cover the need.
- **Strict assignment rule.** Measured on 279 markdown docs from engram, tagteam
  and throughline: a naive keyword rule hit 14 times, a strict prototype 0. The
  cost is that `password: letmein` (no digit) gets through.

## Known limits (documented, not solved)

Passwords in ordinary prose ("the password is ..."), values without a digit,
encoded or deliberately split secrets, and unknown token formats. The drafts a
person confirms remain the main safeguard.

## Files

- New: `core/services/secret_scan.py`,
  `core/management/commands/scan_secrets.py`, `tests/test_secret_scan.py`,
  `tests/test_secret_blocking.py`
- Changed: `core/services/memory_service.py`, `core/admin.py`, `api/views.py`,
  `mcp_server/tools/memory.py`, `mcp_server/tools/ingest.py`,
  `ingestion/file_ingestor.py`, `ingestion/url_scraper.py`,
  `ingestion/obsidian_importer.py`,
  `integrations/claude-code/skills/engram/SKILL.md`, `README.md`,
  `docs/daily-driver.md`, `docs/decision_log.md`, `docs/roadmap.md`

## Success criteria

1. Each rule has a matching example and near misses. Fake secrets in tests are
   assembled at run time, so GitHub's push protection does not trip on them.
2. For every write path (REST create, patch, file, URL, batch; MCP store,
   update, file, URL; vault import; tagteam and identity sync; digest; admin), a
   secret is refused, nothing is written, and `embed` is never called for it.
3. A secret straddling a chunk boundary, or in the last chunk, stores zero
   memories.
4. No response, exception, log line or command output contains the value. Tests
   assert this for every path.
5. An importance-only update works on a row that already contains a secret.
6. Zero findings on the same 279 docs; any hit is reviewed and reported.
7. 10 MB of ordinary text, and of hostile repeated input, scans in under 2
   seconds.
8. Full suite and ruff pass. After deploying to bowie, a fake token sent through
   MCP is refused and `scan_secrets` reports clean.

## Questions for the reviewer

1. Is any path that writes `Memory` rows missing? Known direct writes left alone:
   `auto_tagger` and `entity_extractor`, which derive from text already checked,
   and `memory_decay`, which writes only `decay_factor`.
2. Is the digit requirement the right trade for the assignment rule?
