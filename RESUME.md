# Resume Here

*Last updated: 2026-12-24. Revival roadmap complete (2026-07-12); no cycle active.*

## Where things stand

All five revival phases (9–13) are **approved through full lead/reviewer
tagteam cycles** (lead: claude, reviewer: codex). 487 backend tests green
as of 2026-07-12 (not re-run since).
Full history: `docs/roadmap.md` (statuses), `docs/handoffs/*.jsonl` (review
rounds), `docs/decision_log.md` (decisions), `docs/adoption-log.md`
(usage evidence + open decision gate).

What engram now is: semantic memory (hybrid search, MCP + REST) **plus**
the agent-OS layer built in the revival — ambient session recall,
suggestion-first checkpoints, identity/onboarding, per-agent domain
scoping, and scheduled maintenance.

## First-use setup (what's left)

Checked on this Mac 2026-12-24:

- The MCP registration is in place (user scope, port 8080).
- The SessionStart recall hook is **not** in `~/.claude/settings.json`.
  Reinstall it with step 2 of `integrations/claude-code/README.md`.
- The `/engram` skill is installed but switched off (`skillOverrides` in
  `~/.claude/settings.json`). Turn it back on to use `/engram checkpoint`.
- The identity directory has been scaffolded but is not a git repository yet.

To finish the identity setup:

1. Done: `.venv/bin/python manage.py init_identity`
2. Edit `~/.engram/identity/identity.md` (who you are, house rules for
   agents) and `~/.engram/identity/projects/<domain>.md` per project;
   delete the `example.md` placeholders; `git init` the directory.
   *(Known friction: this lives outside the project — see Future ideas.)*
3. `.venv/bin/python manage.py sync_identity`

## Starting the stack (after a reboot)

Start Docker Desktop first, then:

```bash
cd ~/projects/engram
docker compose up -d db
.venv/bin/python manage.py runserver 8000 &
.venv/bin/python -m mcp_server &
```

## Daily loop

Needs the hook and skill from First-use setup. Full conventions:
`docs/daily-driver.md`.

- New Claude Code session in any repo → hook auto-injects that project's
  status + recent memories (silent if engram is down).
- End of a substantive session → `/engram checkpoint` (drafts, you
  confirm, it stores).
- `start_day` / `switch_project` / `weekly_review` MCP prompts.
- After a few days of real use across ≥2 projects, add a line to
  `docs/adoption-log.md` — that unlocks the deferred project-model
  decision (soft tags vs workspace column).

## Remaining user-assisted steps

- **Windows/WSL2 deployment:** copy-paste checklist in
  `docs/deploy-windows-lan.md` ("Deployment checklist (revival roadmap)").
- **Agent keys** when other tools connect:
  `manage.py agent_keys create <name> --default-domain <slug>`
  (restart the MCP server after the first key).
- **Scheduled maintenance:** cron/launchd snippets in `docs/daily-driver.md`
  ("Automations"), or the compose `scheduler` profile in prod.

## Resuming the tagteam workflow

`/tagteam:handoff status` orients Claude; Codex reads `tagteam contract`.
Phase 14 (dashboard) is the only roadmap phase not started, and it is still
a sketch. To begin it, agree on the approach, write its plan in
`docs/phases/`, then run `/tagteam:handoff start <slug>`
(`tagteam roadmap ready` prints the slug).

`docs/workflows.md` belongs to tagteam and is replaced by `tagteam upgrade`.
Keep engram's own docs out of it; they live in `docs/daily-driver.md`.

## Future ideas (captured 2026-07-12, not yet planned)

- **Dashboard for the agent-OS layer** (candidate Phase 14): the existing
  React dashboard shows raw memories/analytics, but nothing surfaces the
  revival-layer concepts — per-project status snapshots, checkpoints,
  adoption trial, identity files, agent keys, digest history. A
  status-centric view could make daily use much more tangible.
- **Identity-location friction:** markdown files outside the project
  (`~/.engram/identity`) are awkward to work with day-to-day. Options to
  explore in the dashboard phase: edit identity/project files through the
  dashboard, or rethink where the identity repo lives.
