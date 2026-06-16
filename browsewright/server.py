"""
Browsewright — MCP server.

Exposes Browsewright as a tool any MCP client (Claude Desktop, Claude Code, etc.) can
call. Requires the optional `mcp` dependency:

    pip install "browsewright[mcp]"

Run it:

    bw-mcp                 # console script
    python -m browsewright.server # module form

Claude Desktop config (claude_desktop_config.json):

    {
      "mcpServers": {
        "browsewright": { "command": "bw-mcp" }
      }
    }
"""

from __future__ import annotations

from ._platform import suppress_pipe_errors
from .main import search

try:
    from mcp.server.fastmcp import FastMCP
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        "The MCP server needs the 'mcp' package. Install with:\n"
        '    pip install "browsewright[mcp]"\n'
        f"(import error: {exc})"
    ) from exc

mcp = FastMCP("browsewright")


@mcp.tool()
async def read_page(url: str, goal: str) -> str:
    """Read a web page and extract information toward a goal.

    Use this when you have a specific URL and want a synthesized answer rather
    than raw HTML. Handles JS-heavy and bot-protected pages via a real browser.
    Runs in polite mode (respects robots.txt, rate-limited).

    Args:
        url:  The page to read (e.g. "https://stripe.com").
        goal: What to find (e.g. "what does this company do").

    Returns:
        A concise answer extracted from the page, or an explanation if blocked.
    """
    res = await search(url, goal, headless=True, verbose=False, polite=True)
    header = f"[{res.stage}] {res.url}\n\n"
    return header + (res.answer or res.error or "No content extracted.")


def main() -> None:
    suppress_pipe_errors()
    mcp.run()


if __name__ == "__main__":
    main()
