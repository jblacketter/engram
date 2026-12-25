#!/usr/bin/env python3
"""Connect local projects to an engram server on another machine.

For each project: creates agent keys on the server over SSH, limited to that
project's domain, then configures
  - Claude Code's MCP server (local scope, in ~/.claude.json)
  - the recall hook (env in .claude/settings.local.json)
  - Codex's MCP server (.codex/config.toml, kept out of git), with --codex or
    when the project has a tagteam.yaml
Keys are never printed. Parts that are already connected are left alone.

Stdlib only; runs under any Python 3.9+.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "integrations" / "claude-code"))
from engram_recall import resolve_domain  # noqa: E402

KEY_RE = re.compile(r"egk_[\w-]+")


class ConnectError(Exception):
    pass


def git(project, *args):
    return subprocess.run(["git", "-C", str(project), *args], capture_output=True, text=True)


def write_private(path, text):
    """Replace a file's content, readable by the owner only from the start."""
    path.parent.mkdir(exist_ok=True)
    temp = path.with_name(path.name + ".engram-tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(temp, path)


def ensure_ignored(project, name):
    """A key may only go into a file that git ignores and does not track."""
    if git(project, "ls-files", "--error-unmatch", name).returncode == 0:
        raise ConnectError(f"{name} is tracked by git, so a key cannot go there")
    if git(project, "check-ignore", "-q", name).returncode != 0:
        path = Path(git(project, "rev-parse", "--git-path", "info/exclude").stdout.strip())
        exclude = path if path.is_absolute() else project / path
        exclude.parent.mkdir(exist_ok=True)
        old = exclude.read_text() if exclude.exists() else ""
        exclude.write_text(old + ("" if old.endswith("\n") or not old else "\n") + f"/{name}\n")
    if git(project, "check-ignore", "-q", name).returncode != 0:
        raise ConnectError(f"could not make git ignore {name}")


def create_key(args, name, domain):
    # name and domain are [a-z0-9-] only, so they need no shell quoting
    command = (
        f"cd {args.remote_dir} && docker compose -f docker-compose.prod.yml exec -T django "
        f"python manage.py agent_keys create {name} --default-domain {domain}"
    )
    result = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", args.ssh, command],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    match = KEY_RE.search(result.stdout)
    if not match:
        lines = result.stderr.strip().splitlines()
        raise ConnectError(f"no key created: {lines[-1] if lines else 'no output'}")
    return match.group(0)


def connect_claude(project, domain, args):
    name = ".claude/settings.local.json"
    path = project / name
    settings = json.loads(path.read_text()) if path.exists() else {}
    api_url = args.url + "/api"
    if settings.get("env", {}).get("ENGRAM_API_URL") == api_url:
        return "already connected"
    ensure_ignored(project, name)
    key = create_key(args, f"claude-{args.device}-{domain}", domain)
    subprocess.run(
        ["claude", "mcp", "remove", "--scope", "local", "engram"], cwd=project, capture_output=True
    )
    command = ["claude", "mcp", "add", "--transport", "http", "--scope", "local", "engram"]
    command += [args.url + "/mcp", "--header", f"Authorization: Bearer {key}"]
    result = subprocess.run(command, cwd=project, capture_output=True, text=True)
    if result.returncode:
        raise ConnectError("claude mcp add failed: " + KEY_RE.sub("<key>", result.stderr.strip()))
    settings.setdefault("env", {}).update(ENGRAM_API_URL=api_url, ENGRAM_REST_API_KEY=key)
    write_private(path, json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
    return "connected"


def connect_codex(project, domain, args):
    name = ".codex/config.toml"
    path = project / name
    text = path.read_text() if path.exists() else ""
    if "[mcp_servers.engram]" in text:
        return "already connected"
    ensure_ignored(project, name)
    key = create_key(args, f"codex-{args.device}-{domain}", domain)
    if text and not text.endswith("\n"):
        text += "\n"
    text += (
        "\n[mcp_servers.engram]\n"
        f'url = "{args.url}/mcp"\n'
        f'http_headers = {{ Authorization = "Bearer {key}" }}\n'
    )
    write_private(path, text.lstrip("\n"))
    return "connected"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("projects", nargs="+", type=Path)
    parser.add_argument("--url", required=True, help="https address of the server, without a path")
    parser.add_argument("--ssh", required=True, help="user@host that runs the compose stack")
    parser.add_argument("--remote-dir", default="~/projects/engram")
    parser.add_argument("--device", default="mac", help="this machine's name in key names")
    parser.add_argument("--codex", action="store_true", help="connect Codex without tagteam.yaml")
    args = parser.parse_args(argv)
    args.url = args.url.rstrip("/")

    failed = False
    for project in args.projects:
        project = project.expanduser().resolve()
        parts = [("claude", connect_claude)]
        if args.codex or (project / "tagteam.yaml").exists():
            parts.append(("codex", connect_codex))
        for label, connect in parts:
            try:
                if git(project, "rev-parse", "--show-toplevel").stdout.strip() != str(project):
                    raise ConnectError("not the root of a git repository")
                domain = resolve_domain(str(project), {})
                outcome = f"{connect(project, domain, args)} (domain:{domain})"
            except (ConnectError, OSError, ValueError) as exc:
                failed, outcome = True, f"FAILED: {exc}"
            print(f"{project.name} {label}: {outcome}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
