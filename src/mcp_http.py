"""HTTP entrypoint for the same three knowledge tools, on port 8001.

This is the header-authenticated companion to the stdio MCP server. The team
still comes only from ``X-API-Key``.
"""

from __future__ import annotations

import os

import uvicorn

from .api import create_app
from .config import get_settings


def main() -> None:
    port = int(os.environ.get("SKA_MCP_PORT", "8001"))
    uvicorn.run(create_app(get_settings()), host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
