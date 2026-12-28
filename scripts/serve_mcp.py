# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp==1.30.0"]
# ///
"""Optional stdio MCP adapter scoped to one existing Rex Serve block."""

import json
import subprocess
import sys
from typing import Literal
from uuid import uuid4

from mcp.server.fastmcp import FastMCP


def server(block: str):
    mcp = FastMCP("Elide Serve")
    client = str(uuid4())

    @mcp.tool()
    def serve_navigation(
        operation: Literal[
            "status", "request", "next", "previous", "logs", "live", "release"
        ],
    ) -> dict:
        """Read dashboard counts and control status. Request navigation once and wait for the user to grant it.
        Only navigate while owner is agent and yours is true. Logs toggles focus, live follows new traffic.
        Release when done. Stop immediately on takeover. Server lifecycle and request content stay local.
        """
        result = subprocess.run(
            [
                "rex",
                "block",
                "call",
                "-b",
                block,
                "navigation",
                json.dumps(dict(client=client, operation=operation)),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
        return json.loads(result.stdout)

    return mcp


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].startswith("block:"):
        sys.exit("Usage: uv run scripts/serve_mcp.py block:ID")
    server(sys.argv[1]).run(transport="stdio")
