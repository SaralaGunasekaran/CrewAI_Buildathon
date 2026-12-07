"""
ShopEase MCP server (stdio). Started ONCE by crew/crew.py and kept alive.

Golden rule for stdio MCP servers: NEVER print to stdout.
stdout is the channel the agent uses to talk to this server.
"""
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# While importing / loading heavy libraries, send any stray print() to stderr
_real_stdout = sys.stdout
sys.stdout = sys.stderr
logging.basicConfig(stream=sys.stderr, level=logging.WARNING)

from mcp.server.fastmcp import FastMCP

from mcp_server.tools.product_tools import search_products
from mcp_server.tools.cart_tools import add_to_cart, remove_from_cart, view_cart
from mcp_server.tools.catalog_tools import list_products_by_category
from mcp_server.tools.order_tools import get_order_details
from mcp_server.tools.email_tools import send_escalation_email
from mcp_server.tools.faq_tools import load_faq_index, search_faq

# Load the FAISS index EAGERLY at start-up + one warm-up search,
# so the first customer question is fast and nothing loads mid-call.
try:
    db = load_faq_index()
    print("[MCP] FAQ index loaded", file=sys.stderr)
    db.similarity_search("warm up", k=1)
    print("[MCP] FAQ warm-up search OK", file=sys.stderr)
except Exception as e:  # server still starts; search_faq will retry later
    print(f"[MCP] FAQ start-up problem (check OPENAI_API_KEY / vector_store): {e}", file=sys.stderr)

mcp = FastMCP("shopease-tools")

# Register every tool (the function's docstring becomes the tool description)
for fn in [search_products, list_products_by_category, add_to_cart, remove_from_cart, view_cart,
           get_order_details, search_faq, send_escalation_email]:
    mcp.add_tool(fn)

if __name__ == "__main__":
    sys.stdout = _real_stdout          # give stdout back to MCP
    mcp.run(transport="stdio")
