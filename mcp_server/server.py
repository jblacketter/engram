import os
import sys

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "engram.settings.development")
django.setup()

from django.conf import settings  # noqa: E402
from fastmcp import FastMCP  # noqa: E402

from mcp_server.auth import build_auth  # noqa: E402
from mcp_server.errors import SafeErrors  # noqa: E402

mcp = FastMCP("engram", auth=build_auth(), middleware=[SafeErrors()])

# Import tool/prompt modules to register @mcp.tool() / @mcp.prompt() decorators
import mcp_server.tools  # noqa: F401, E402
import mcp_server.prompts  # noqa: F401, E402
import mcp_server.resources  # noqa: F401, E402


def main():
    host = settings.MCP_HOST
    if mcp.auth is None and host not in ("127.0.0.1", "::1", "localhost"):
        print(
            f"WARNING: the MCP server is listening on {host} without authentication. "
            "Anyone who can reach it can read, change and delete memories. "
            "Set MCP_API_KEY, or unset MCP_HOST to listen on this machine only.",
            file=sys.stderr,
        )
    mcp.run(transport="streamable-http", host=host, port=8080)
