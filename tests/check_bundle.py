"""Starts the server from an unpacked bundle, the way an MCP client does, and asks it one question.

python tests/check_bundle.py <folder>
"""

import asyncio
import json
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters, stdio_client

TOOLS = {"sales", "find_customers", "customer_orders", "order_details", "waiting_orders"}


async def main(folder: Path) -> None:
    config = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["server"]["mcp_config"]
    args = [a.replace("${__dirname}", str(folder)) for a in config["args"]]
    async with Client(stdio_client(StdioServerParameters(command=config["command"], args=args))) as client:
        tools = {t.name for t in (await client.list_tools()).tools}
        assert tools == TOOLS, tools
        result = await client.call_tool("find_customers", {"name": "Anna Moreau"})
        assert not result.is_error, result
        assert len(result.structured_content["rows"]) == 4, result.structured_content
    print("The bundle works: 5 tools, and the sample shop answers.")


asyncio.run(main(Path(sys.argv[1]).resolve()))
