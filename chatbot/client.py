import os
import sys
import json
import asyncio
import logging
from typing import Any, Dict, List, Optional
from contextlib import AsyncExitStack
from dotenv import load_dotenv

load_dotenv()

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import mcp.types as types

logger = logging.getLogger("chatbot.client")
if not logger.handlers:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("[%(asctime)s] %(levelname)s [%(name)s]: %(message)s"))
    logger.addHandler(handler)
logger.setLevel(os.getenv("MCP_LOG_LEVEL", "INFO").upper())


def mcp_tool_to_openai_tool(tool: types.Tool) -> Dict[str, Any]:
    """Convert an MCP Tool object to OpenAI function calling format."""
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description or "",
            "parameters": tool.inputSchema if hasattr(tool, "inputSchema") else {"type": "object", "properties": {}}
        }
    }


class MCPClient:
    """
    Manages a persistent client connection, protocol lifecycle, tool schema caching,
    and serialized invocation over stdio with the Unified FastMCP Server.
    """
    def __init__(self, server_script_or_module: str = "mcp_server.server"):
        self.server_target = server_script_or_module
        self._tools: List[types.Tool] = []
        self._openai_tools: List[Dict[str, Any]] = []
        self._exit_stack: Optional[AsyncExitStack] = None
        self._session: Optional[ClientSession] = None
        self._lock = asyncio.Lock()

    def get_server_params(self) -> StdioServerParameters:
        """Construct StdioServerParameters pointing to the Python virtual environment and server module."""
        env = dict(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        return StdioServerParameters(
            command=sys.executable,
            args=["-m", self.server_target],
            env=env
        )

    async def connect(self) -> ClientSession:
        """Ensure a persistent FastMCP stdio subprocess and ClientSession are active."""
        if self._session is not None:
            return self._session

        await self._close_unlocked()
        stack = AsyncExitStack()
        try:
            server_params = self.get_server_params()
            read_stream, write_stream = await stack.enter_async_context(stdio_client(server_params))
            session = await stack.enter_async_context(ClientSession(read_stream, write_stream))
            await session.initialize()
            self._exit_stack = stack
            self._session = session
            logger.info("Established persistent stdio session with FastMCP server.")
            return session
        except Exception:
            await stack.aclose()
            raise

    async def _close_unlocked(self) -> None:
        self._session = None
        if self._exit_stack is not None:
            try:
                await self._exit_stack.aclose()
            except Exception as e:
                logger.debug(f"Ignored error closing MCP exit stack: {e}")
            finally:
                self._exit_stack = None

    async def close(self) -> None:
        """Cleanly shut down the persistent FastMCP server process."""
        async with self._lock:
            await self._close_unlocked()
            logger.info("Closed persistent FastMCP stdio session.")

    async def fetch_tools(self, force_refresh: bool = False) -> List[Dict[str, Any]]:
        """Fetch all registered tools from the persistent MCP server and cache OpenAI schemas."""
        if self._openai_tools and not force_refresh:
            return self._openai_tools

        async with self._lock:
            for attempt in range(2):
                try:
                    session = await self.connect()
                    tool_list_result = await session.list_tools()
                    self._tools = tool_list_result.tools
                    self._openai_tools = [mcp_tool_to_openai_tool(t) for t in self._tools]
                    logger.info(f"Loaded {len(self._openai_tools)} tools from persistent MCP server.")
                    return self._openai_tools
                except Exception as e:
                    logger.warning(f"fetch_tools attempt {attempt + 1} failed ({e}); resetting session...")
                    await self._close_unlocked()
                    if attempt == 1:
                        raise
        return self._openai_tools

    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> Any:
        """Call a specific tool on the persistent MCP server with automatic reconnect on broken pipe."""
        async with self._lock:
            for attempt in range(2):
                try:
                    session = await self.connect()
                    logger.info(f"Invoking MCP tool '{name}' with arguments: {arguments}")
                    result = await session.call_tool(name=name, arguments=arguments)
                    if result.content and len(result.content) > 0:
                        first_block = result.content[0]
                        if hasattr(first_block, "text"):
                            try:
                                return json.loads(first_block.text)
                            except json.JSONDecodeError:
                                return first_block.text
                    return result
                except Exception as e:
                    logger.warning(f"call_tool('{name}') attempt {attempt + 1} failed ({e}); resetting session...")
                    await self._close_unlocked()
                    if attempt == 1:
                        return {
                            "status": "error",
                            "data": None,
                            "error": {"code": "MCP_TRANSPORT_ERROR", "message": str(e)}
                        }

    @property
    def cached_openai_tools(self) -> List[Dict[str, Any]]:
        return self._openai_tools
