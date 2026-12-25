# Phase: Fly Secrets

## Summary

The arbiter's rule (2026-12-24): Fly.io secrets are never copied, from any
environment. Engram's secret check does not enforce that yet. It misses Fly
tokens, most values in `fly secrets set`, and names such as `ENCRYPTION_KEY`.

This phase adds three rules to the existing detector. Every write path, refusal
message, log line and `scan_secrets` already goes through it, so nothing else
changes. The rules apply to every project. Secret names stay allowed: "SENDGRID
is set on stage" can be stored.

It comes before connecting `northstar-test-automation`, which is separate work.

## What is missed today

Checked on 2026-12-24 with made-up values against the deployed rules:

| Text | Refused? |
|---|---|
| `FLY_API_TOKEN=fo1_...` | yes |
| `DATABASE_URL=` with a password in the URL | yes |
| `fly secrets set STRIPE_API_KEY=...` | yes |
| `FlyV1 fm2_...` or `fo1_...` with no name | no |
| `FLY_API_TOKEN="FlyV1 fm2_..."` | no |
| `fly secrets set SENDGRID=...` | no |
| `ENCRYPTION_KEY=...`, `SIGNING_KEY=...` | no |

## Scope

All in `core/services/secret_scan.py`.

1. **Fly tokens: "a Fly.io token".** Prefixes `fm1r_`, `fm1a_`, `fm2_` and `fo1_`
   (from `format.go` in superfly/macaroon), then 20 or more characters from
   `A-Z a-z 0-9 + / = _ -`. Also `FlyV1` followed by a space and a value like that,
   so a new prefix is still caught. The existing "one repeated character is an
   example" check applies.

2. **Secret commands: "a value in a secrets command".** In `secrets set` and
   `secrets import`, every value is refused whatever its name or length.
   - `secrets set`: each `NAME=value` up to the end of the command, across `\`
     line continuations, with flags in any position and quoted or bare values.
   - `secrets import`: pairs in a here-document that feeds it, and pairs before
     the pipe on the same line (`echo "NAME=value" | fly secrets import`).
   - The tool name is not required, so `flyctl`, `fly -a app secrets set` and
     other tools with the same command are covered.
   - Allowed: the existing placeholders (`<...>`, `$NAME`, `$(...)`, `...`, `****`),
     `NAME=-` (read from stdin), stand-in words (`value`, `secret`, `example`,
     `your-...`), and a short fixed list of plain settings: numbers of up to five
     digits, `true`, `false`, log levels and environment names. Anything else is
     refused.

3. **Key names: "a key or token".** A name in capitals ending in `_KEY`, or
   `encryption_key` / `signing_key` in any case, with a value of 16 or more
   characters that has both letters and digits. `PUBLIC` and `PUBLISHABLE` names
   are allowed, and so are the existing placeholders, paths and function calls.

4. **Docs.** README (caught and not caught), and the `/engram` skill: never copy
   the value of a Fly secret; the name and the environment are fine.

Out of scope: connecting Northstar and its agent instructions; customer data,
which cannot be told apart from the fake data allowed from dev, qa and stage;
production snapshot output, which needs an instruction since the server cannot
know where text came from; an override; new dependencies; migrations.

## Decisions

- **Refuse every value in a secrets command**, not just those that look random.
  The command itself says the value is a secret, and the rule is "never".
- **A fixed list of plain settings is let through.** Fly apps often set ordinary
  settings the same way. In the Northstar docs, the clear false alarms were a port
  number and environment names, repeated across copies of one deployment guide.
- **`_KEY` needs capitals and a random-looking value.** Lowercase `cache_key`,
  `primary_key` and `foreign_key` are ordinary code.
- **All projects, not just Northstar.** Per-project rules would add settings to get
  wrong, and nobody needs to store these values.

## Measured with a prototype

New matches, on markdown files only:

| Docs | Files | Fly tokens | Commands | `_KEY` |
|---|---|---|---|---|
| engram, tagteam, throughline | 352 | 0 | 0 | 0 |
| Northstar folder, copies included | 1515 | 0 | 25 | 0 |

The prototype had no list of plain settings. Of the 25, 24 are the port and
environment values in copies of the deployment guide, which the list allows. The
other is a 43-character value in one README; its shape does not say whether it
is an example, and refusing it is right either way. Northstar was scanned
locally, and only names, counts and the shape of values were printed.

## Known limits (documented, not solved)

A Fly secret pasted alone, with no telling name and no known format, cannot be
recognized. The same goes for `printenv` output from a Fly machine, except for
lines another rule catches. For these the instruction to agents is the safeguard.

## Files

- Changed: `core/services/secret_scan.py`, `tests/test_secret_scan.py`,
  `tests/test_secret_blocking.py`, `README.md`,
  `integrations/claude-code/skills/engram/SKILL.md`, `docs/roadmap.md`,
  `docs/decision_log.md`

## Success criteria

1. Every "no" row in the table above is refused, and so are: each token prefix, two
   comma-joined tokens, an `Authorization: FlyV1` header, a second and third pair
   in one command, a pair after `\` and a newline, a flag before and after the
   pairs, quoted values with spaces, a two-character value, a here-document
   (including a `"""` multi-line value), and a piped `echo`.
2. Not refused: secret names in prose, `fly secrets list` output with its digests,
   `fly secrets unset NAME`, `cat .env | fly secrets import`, `NAME=-`, each kind
   of placeholder, each plain setting, a `PUBLIC` key, and lowercase `cache_key`.
   Pairs after the command has ended are not judged by its rule.
3. One case per new rule goes through REST and MCP create: nothing is stored,
   `embed` is not called, and neither the reply nor the log contains the value.
   `scan_secrets` finds the same cases in old rows.
4. Existing detector and blocking tests pass unchanged.
5. The same docs are scanned again. Every hit is reviewed and reported by rule and
   location, never by value.
6. Each hostile 10 MB input, including repeated and unterminated `secrets set`,
   `secrets import <<X`, `fm2_`, `FlyV1` and `A_KEY=`, scans in under 2 seconds.
   The worst case today is 1.95 s, so the new rules must add almost nothing when
   their markers are absent. Here-documents are read for a bounded length and
   scanning resumes after them, so repeats stay linear.
7. Full suite and ruff pass. After deploying to bowie, a fake Fly token and a fake
   `fly secrets set` sent through MCP are refused, and `scan_secrets` is clean.
