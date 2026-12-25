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
   | URL credentials | `scheme://user:<password>@host` |
   | Auth headers | `Authorization: Bearer` or `Basic` with a real value |
   | Password fields | `password`, `passwd`, `pwd`, `passphrase` with a value of 6+ characters, **no digit needed**, in one of three shapes: `NAME=value`, a quoted value, or `name: value` where that single word ends the line |
   | Other assignments | `secret`, `token`, `api_key`, `AccountKey` and similar names, or a password name in any other shape, then `:` or `=`, then a value of 8+ characters containing a digit |

   Text is checked as given and, for URLs, percent-decoded too. Password fields,
   assignments and URL credentials ignore placeholders: `<...>`, `${...}`,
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

4. **Enrichment.** `auto_tagger` and `entity_extractor` save model output
   directly, and `manage.py enrich` also runs on old rows. Each one checks, in
   order: the memory's content (a row that already holds a secret is not
   enriched, since even the TF-IDF fallback could copy part of it into a tag),
   the raw model output before it is normalized (normalizing strips the
   punctuation the rules rely on), and the generated values before saving. A
   match leaves that field untouched.
   - Automatic enrichment runs after the memory is committed, so the create still
     succeeds and the log says enrichment was blocked. Tags and entities are
     tried separately, so one being blocked does not skip the other.
   - `manage.py enrich` reports the memory ID and rule, and carries on.
   - `llm_client` logs the length of a non-JSON reply instead of its text.

5. **Django admin becomes view and delete only for memories.** It saves the model
   directly, and a rejected form would re-display what was typed. It is also
   already wrong for edits: changing content there does not re-embed it, so
   search goes stale. Without add and change permission there is no form to
   re-render, and a POST gets a 403. Edits stay available through REST and MCP.

6. **What callers see.**
   - REST: 400 with `code: "secret_detected"` and
     `error: "Blocked: content line 3 looks like a GitHub token. Remove it and try again."`
   - Batch: a blocked item is `{"index", "type", "status": "error", "code":
     "secret_detected", "error"}`. Other items are processed as usual and the HTTP
     status does not change.
   - MCP argument errors (a wrong type) name the argument and never quote the
     input, which the framework does by default.
   - MCP: the same sentence as the tool result, plus an instruction not to
     encode, split or disguise the value.
   - tagteam and identity sync: an entry in the existing `errors` report. The
     existing row is untouched.
   - For metadata, the location is just "metadata": the key itself may be the
     secret.
   - Server log: one warning with rule names only.

7. **Nothing repeats the value, including code outside `memory_service`.**
   - **URLs:** the input URL is checked before `_validate_url`, and every redirect
     target before it is validated or fetched. So a blocked URL causes no DNS
     lookup, no request, and no httpx log line.
   - **Domain tags:** `check_write_tags` and `constrain_read_tags` run before the
     service and name the refused domain. They keep their 403, but a name that
     matches a rule is replaced with "(name withheld)".
   - **File names and paths:** `safe_label(name)` does the same wherever a name
     reaches a message, including the unsupported-extension error and the `file`
     field in vault results.
   - **Last line of defence:** `safe_text(message)` withholds a whole message that
     matches a rule. It is applied where exceptions become output: batch results,
     MCP ingest errors, vault results, the ingest and enrich commands, and every
     entry of the tagteam and identity sync reports.
   - **Validation errors:** DRF choice errors quote the input, so the batch
     `type` field gets a fixed message.

8. **`manage.py scan_secrets`.** Read-only. Lists memory IDs, fields, lines and
   rules for rows already stored, never values. Exits 1 when it finds any. Run it
   after deploying, and whenever rules change.

9. **`/engram` skill and docs.** The skill leaves secrets out of drafts and, when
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
- **Two assignment rules.** Measured on 280 markdown docs from engram, tagteam
  and throughline: a naive keyword rule hit 14 times. The digit-based rule hit 0,
  and so did each of the three digit-free password shapes. Allowing any word
  after `password:` hit ordinary prose ("password: required for login"), which is
  why the word must end the line. This measures false alarms only; the tests
  carry the examples that must be caught.
- **Admin loses add and edit** rather than gaining a special safe form.

## Known limits (documented, not solved)

Passwords in ordinary prose ("the password is ..."), digit-free values for names
other than password, encoded or deliberately split secrets, and unknown token formats. The drafts a
person confirms remain the main safeguard.

## Files

- New: `core/services/secret_scan.py`,
  `core/management/commands/scan_secrets.py`, `tests/test_secret_scan.py`,
  `tests/test_secret_blocking.py`
- Changed: `core/services/{memory_service,scoping,tagteam_ingest,identity_service}.py`,
  `core/admin.py`, `api/views.py`, `api/serializers.py`,
  `mcp_server/tools/{memory,ingest}.py`,
  `ingestion/{file_ingestor,url_scraper,obsidian_importer,batch_processor}.py`,
  `ingestion/management/commands/ingest.py`,
  `intelligence/{auto_tagger,entity_extractor,llm_client}.py`,
  `intelligence/management/commands/enrich.py`,
  `integrations/claude-code/skills/engram/SKILL.md`, `README.md`,
  `docs/daily-driver.md`, `docs/decision_log.md`, `docs/roadmap.md`

## Success criteria

1. Each rule has examples that must match and near misses that must not,
   including `password: letmein`, `password: correct-horse-battery`,
   `{"password": "opensesame"}` and "password: required for login". Fake secrets
   in tests are assembled at run time, so GitHub's push protection does not trip.
2. For every write path (REST create, patch, file, URL, batch; MCP store,
   update, file, URL; vault import; tagteam and identity sync; digest), a secret
   is refused, nothing is written, and `embed` is never called for it.
3. A secret straddling a chunk boundary, or in the last chunk, stores zero
   memories.
4. Enrichment, automatic and through `manage.py enrich`, with a fake secret in the
   model's reply: the field is unchanged, the create still returns success, and
   the other enrichment still runs. For an old row whose content has one, both
   are skipped before the model is called.
5. With the fake value placed in turn in content, a tag, a disallowed domain tag, a
   metadata value, a metadata key, a file name, a file extension, the input URL,
   a redirect target, a batch `type` and a non-JSON model reply: no response,
   report, command output or captured log contains it. For URLs, neither DNS nor
   the HTTP client is called for the blocked address.
6. Admin: real POSTs to the add and change pages, alone and with other invalid
   fields, return 403, do not contain the value, and leave the row unchanged.
   Viewing and deleting still work.
7. A mixed batch stores its clean items and marks the blocked one with
   `secret_detected`.
8. An importance-only update works on a row that already contains a secret.
9. Zero findings on the same docs; any hit is reviewed and reported.
10. 10 MB of ordinary text, and of hostile repeated input, scans in under 2
    seconds.
11. Full suite and ruff pass. After deploying to bowie, a fake token sent through
    MCP is refused and `scan_secrets` reports clean.
