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
   `secrets import`, every literal value is refused whatever its name, length or
   content. No value is exempt for looking ordinary: a port number, `production`
   or the word `secret` can be the credential.
   - **Arguments:** each `NAME=value` up to the end of the command, across `\`
     line continuations, with flags in any position and quoted or bare values.
   - **Standard input,** for `secrets import` and for `secrets set NAME=-`: the
     pipeline that feeds the command, a here-string, and a here-document. The
     pipeline is followed back across lines that end in `\` or `|`.
   - **Here-documents** may hold only blank lines, comments and `NAME=` followed by
     an allowed reference. Any other line is refused, which covers multi-line
     values.
   - **Allowed values** must match one of these as a whole: `<text>`, `$NAME`,
     `${NAME}`, `$env:NAME`, `{{text}}`, `...` or `…`, three or more `*` or `x`, `-`
     (standard input), nothing at all, or one of the safe reads below. So
     `$NAME-suffix`, `${NAME:-literal}` and `<a>b` are refused. This is a new
     whole-value check; `_is_placeholder`, which looks at the start of a value, is
     not used here.
   - **Command substitution is refused by default,** since any command can produce
     a literal. Only three whole forms are safe: `$(cat PATH)`, `$(< PATH)` and
     `$(openssl rand -hex N)` (or `-base64 N`). `PATH` is one plain file path and
     `N` a number: no quotes, nesting, pipes, redirections or other operators.
   - **A feeding pipeline is refused by default too.** The safe forms are a single
     `cat PATH |`, `< PATH`, and `echo` or `printf` whose arguments are all allowed
     references (plus a format such as `'%s\n'`, or `NAME=` before the reference
     for `import`). Any other command or extra stage is refused.
   - **Markdown tables** use `|` as well. In a table row, the cell holding the
     command is judged on its own, but an `echo` or `printf` with a literal in the
     cell before it is still refused.
   - **Too long to read is refused.** A command, pipeline or here-document is read
     for at most 64 KB. If it has not ended by then, or a here-document is never
     closed, that is itself a finding, so a late value cannot slip through.
   - The tool name is not required, so `flyctl`, `fly -a app secrets set` and
     other tools with the same command are covered.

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
- **Plain settings in these commands are refused too.** Round 1 proposed a list of
  allowed settings; the reviewer pointed out that any of them can be a credential.
  The cost is small: in the Northstar docs it affects one deployment guide. The
  fix there is a placeholder (`PORT=<port>`), and the README will say so.
- **`_KEY` needs capitals and a random-looking value.** Lowercase `cache_key`,
  `primary_key` and `foreign_key` are ordinary code.
- **All projects, not just Northstar.** Per-project rules would add settings to get
  wrong, and nobody needs to store these values.

- **Safe forms are listed; dangerous ones are not.** A list of commands that can
  print a literal is never complete, and this is not a shell interpreter. The cost
  is that real but unlisted reads, such as `$(cat f | base64)` or a password
  manager's command, are refused. Writing `NAME=<value>` instead always works.

## Measured with a prototype

New matches, on markdown files only:

| Docs | Files | Fly tokens | Commands | `_KEY` |
|---|---|---|---|---|
| engram, tagteam, throughline | 352 | 0 | 0 | 0 |
| Northstar folder, copies included | 1515 | 0 | 25 | 0 |

Of the 25, 24 are port and environment values in copies of one deployment guide.
They stay refused; the guide needs placeholders before it can be stored. The other
is a 43-character value in one README; its shape does not say whether it is an
example. Northstar was scanned locally, and only names, counts and the shape of
values were printed. The prototype did not cover standard input for `secrets set`;
criterion 5 measures the finished rules.

## Known limits (documented, not solved)

A Fly secret pasted alone, with no telling name and no known format, cannot be
recognized. The same goes for `printenv` output from a Fly machine, except for
lines another rule catches. Nor is a value followed through a shell script, such as
set into a variable on one line and used on the next, unless its name gives it away. For these the instruction to agents is the safeguard.

## Files

- Changed: `core/services/secret_scan.py`, `tests/test_secret_scan.py`,
  `tests/test_secret_blocking.py`, `README.md`,
  `integrations/claude-code/skills/engram/SKILL.md`, `docs/roadmap.md`,
  `docs/decision_log.md`

## Success criteria

1. Refused:
   - every "no" row in the table above, each token prefix, two comma-joined
     tokens, and an `Authorization: FlyV1` header
   - in `secrets set`: a second and third pair, a pair after `\` and a newline, a
     flag before and after the pairs, and quoted values with spaces
   - values that look harmless: `1234`, `8080`, `production`, `true`, `secret`
   - mixed values: a reference with a literal before or after it, a default
     (`${NAME:-literal}`), and a literal that starts with `$`, `<`, `*` or `(`
   - command substitutions: an inline here-document inside `$(cat <<X ...)`,
     `$(print -r -- demo)`, `$(echo demo)`, an unknown command, and a safe form with
     a pipe, a second command or a nested substitution added
   - pipelines: an unknown command, and `cat PATH` with a second stage
   - through standard input, for both `set NAME=-` and `import`: `echo` and
     `printf` with a literal, the same pipeline continued over two lines, a
     here-string, and a here-document with a pair or a `"""` multi-line value
   - a here-document that is never closed, and one whose only literal comes after
     the 64 KB bound
2. Not refused: secret names in prose, `fly secrets list` output with its digests,
   `fly secrets unset NAME`, `cat .env | fly secrets import`,
   `fly secrets import < .env`, `echo "$NAME" | fly secrets set NAME=-`, a bare
   `NAME=-`, each allowed form in rule 2, each safe `$(...)` read, a table row
   that names the command, a here-document of references, a
   `PUBLIC` key, and lowercase `cache_key`. Pairs after the command has ended are
   not judged by its rule.
3. One case per new rule goes through REST and MCP create: nothing is stored,
   `embed` is not called, and neither the reply nor the log contains the value.
   `scan_secrets` finds the same cases in old rows.
4. Existing detector and blocking tests pass unchanged.
5. The same docs are scanned again. Every hit is reviewed and reported by rule and
   location, never by value.
6. Each hostile 10 MB input scans in under 2 seconds: repeated and unterminated
   `secrets set`, `secrets import <<X`, long `echo a |` pipelines, `fm2_`, `FlyV1`
   and `A_KEY=`. The worst case today is 1.95 s, so each rule first looks for its
   literal marker and does nothing without it. Each command, pipeline and
   here-document is read once, and scanning resumes after it.
7. Full suite and ruff pass. After deploying to bowie, a fake Fly token and a fake
   `fly secrets set` sent through MCP are refused, and `scan_secrets` is clean.
