import sys
import asyncio
import logging
from mcp import ClientSession

# This uses the top-level mcp package to reach the sse_client
# This is often more stable for Pylance/VS Code resolvers
from mcp.client.sse import sse_client

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def main():
    url = "https://metabase.blitznow.in/api/mcp"

    try:
        async with sse_client(url) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()

                # List tools to verify connectivity
                tools = await session.list_tools()
                logger.info(f"Available tools: {tools}")

                # Fetch data
                result = await session.call_tool(
                    "query_card",
                    arguments={"card_id": "YOUR_CARD_ID", "awb": "YOUR_AWB"}
                )
                print(result)

    except Exception as e:
        logger.error(f"Connection error: {e}")

if __name__ == "__main__":
    asyncio.run(main())