"""scripts/connect_project.py: keys must never reach git or the terminal."""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "connect_project.py"
spec = importlib.util.spec_from_file_location("connect_project", SCRIPT)
connect = importlib.util.module_from_spec(spec)
spec.loader.exec_module(connect)

URL = "https://engram.example:8443"
ARGS = ["--url", URL + "/", "--ssh", "me@host"]


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = (tmp_path / "My_Project").resolve()
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    # The developer's own global ignore file must not decide the result
    subprocess.run(["git", "-C", str(root), "config", "core.excludesFile", "/dev/null"], check=True)
    (root / "tagteam.yaml").write_text("")
    real_run = subprocess.run
    root_calls = []

    def fake_run(command, **kwargs):
        if command[0] == "git":
            return real_run(command, **kwargs)
        root_calls.append(command)
        if command[0] == "ssh":
            name = command[-1].split(" create ")[1].split()[0]
            return subprocess.CompletedProcess(command, 0, f"key: egk_secret-{name}\n", "")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(connect.subprocess, "run", fake_run)
    return root, root_calls


def untracked(root):
    command = ["git", "-C", str(root), "status", "--porcelain", "-uall"]
    return subprocess.run(command, capture_output=True, text=True).stdout


def test_connects_claude_and_codex_without_exposing_keys(project, capsys):
    root, calls = project
    settings = root / ".claude" / "settings.local.json"
    settings.parent.mkdir()
    settings.write_text(json.dumps({"permissions": {"allow": ["X"]}, "env": {"A": "1"}}))

    assert connect.main([str(root), *ARGS]) == 0

    saved = json.loads(settings.read_text())
    assert saved["permissions"] == {"allow": ["X"]}
    assert saved["env"] == {
        "A": "1",
        "ENGRAM_API_URL": URL + "/api",
        "ENGRAM_REST_API_KEY": "egk_secret-claude-mac-my-project",
    }
    codex = root / ".codex" / "config.toml"
    assert f'url = "{URL}/mcp"' in codex.read_text()
    assert "Bearer egk_secret-codex-mac-my-project" in codex.read_text()
    assert [p.stat().st_mode & 0o777 for p in (settings, codex)] == [0o600, 0o600]
    assert "egk_" not in capsys.readouterr().out
    assert untracked(root) == "?? tagteam.yaml\n"
    assert all("--default-domain my-project" in c[-1] for c in calls if c[0] == "ssh")

    calls.clear()
    assert connect.main([str(root), *ARGS]) == 0
    assert calls == []  # a second run creates no keys


def test_keeps_existing_codex_config(project):
    root, _ = project
    codex = root / ".codex" / "config.toml"
    codex.parent.mkdir()
    codex.write_text('model = "x"')
    connect.main([str(root), *ARGS])
    assert codex.read_text().startswith('model = "x"\n\n[mcp_servers.engram]\n')


def test_refuses_a_tracked_file_before_creating_a_key(project, capsys):
    root, calls = project
    codex = root / ".codex" / "config.toml"
    codex.parent.mkdir()
    codex.write_text('model = "x"\n')
    subprocess.run(["git", "-C", str(root), "add", ".codex/config.toml"], check=True)
    assert connect.main([str(root), *ARGS]) == 1
    assert "tracked by git" in capsys.readouterr().out
    assert codex.read_text() == 'model = "x"\n'
    assert not any("codex-mac" in str(c) for c in calls)


def test_rejects_a_folder_that_is_not_a_repository(project, tmp_path, capsys):
    _, calls = project
    plain = tmp_path / "plain"
    plain.mkdir()
    assert connect.main([str(plain), *ARGS]) == 1
    assert "not the root of a git repository" in capsys.readouterr().out
    assert calls == []
