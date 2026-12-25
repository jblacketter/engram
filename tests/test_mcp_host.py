"""The MCP server must not be reachable from the network by accident."""

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from mcp_server import server

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize(
    "value,expected",
    [(None, "127.0.0.1"), ("", "127.0.0.1"), ("0.0.0.0", "0.0.0.0")],
)
def test_host_setting(value, expected, tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "MCP_HOST"}
    env.update(DJANGO_SECRET_KEY="test", PYTHONPATH=str(ROOT))
    if value is not None:
        env["MCP_HOST"] = value
    # load_dotenv is disabled so a developer's own .env cannot decide the result
    code = (
        "import dotenv; dotenv.load_dotenv = lambda *a, **k: None; "
        "from engram.settings import base; print(base.MCP_HOST)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, cwd=tmp_path, capture_output=True, text=True
    )
    assert result.stdout.strip() == expected, result.stderr


@pytest.mark.parametrize(
    "host,auth,warns",
    [
        ("127.0.0.1", None, False),
        ("0.0.0.0", None, True),
        ("0.0.0.0", object(), False),
    ],
)
def test_main_uses_the_setting_and_warns_when_open(settings, capsys, host, auth, warns):
    settings.MCP_HOST = host
    with patch.object(server, "mcp") as mcp:
        mcp.auth = auth
        server.main()
    mcp.run.assert_called_once_with(transport="streamable-http", host=host, port=8080)
    assert ("without authentication" in capsys.readouterr().err) is warns


def test_containers_listen_beyond_loopback():
    compose = (ROOT / "docker-compose.prod.yml").read_text()
    service = compose.split("\n  mcp:\n")[1].split("\n  scheduler:\n")[0]
    # Set in "environment", which beats a value inherited from env_file
    assert "MCP_HOST: 0.0.0.0" in service
    assert "ENV MCP_HOST=0.0.0.0" in (ROOT / "Dockerfile.mcp").read_text()
