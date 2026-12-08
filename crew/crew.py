"""
ShopEase crew: hierarchical (manager + 2 workers) with memory.

SPEED: the MCP server and the Crew are created ONCE (start()) and reused
for every question. Before, a new MCP server process was started per question.
"""
import atexit
import os
import sys
import threading
from pathlib import Path

from dotenv import load_dotenv
from crewai import Crew, Process
from crewai_tools import MCPServerAdapter
from mcp import StdioServerParameters

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from crew.agents import build_agents   # noqa: E402
from crew.tasks import build_task      # noqa: E402
from crew.guardrails import check_input, clean_output   # noqa: E402  NEW: guardrails (+ NeMo)

SERVER = ROOT / "mcp_server" / "server.py"
SUPPORT_TOOL_NAMES = {"search_faq", "send_escalation_email"}   # rest go to cart/order agent
MAX_TURNS = 5             # only the last 5 Q&A pairs are sent as history (shorter prompt = faster)

CHAT_HISTORY = {}         # session_id -> list of (speaker, text)
_adapter = None
_crew = None
_lock = threading.Lock()


def start():
    """Start the MCP server + build the crew. Safe to call many times."""
    global _adapter, _crew
    if _crew is not None:
        return
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    params = StdioServerParameters(
        command=sys.executable, args=[str(SERVER)], env=env, cwd=str(ROOT)
    )
    _adapter = MCPServerAdapter(params, connect_timeout=120)   # stays open until stop()
    tools = list(_adapter.tools)
    print("[crew] MCP tools:", [t.name for t in tools])

    support_tools = [t for t in tools if t.name in SUPPORT_TOOL_NAMES]
    cart_tools = [t for t in tools if t.name not in SUPPORT_TOOL_NAMES]
    manager, cart_agent, support_agent = build_agents(cart_tools, support_tools)

    _crew = Crew(
        agents=[cart_agent, support_agent],
        tasks=[build_task()],
        process=Process.hierarchical,
        manager_agent=manager,
        memory=True,
        cache=False,        # cart changes, so never reuse old tool results
        verbose=False,      # printing every step slows things down; set True to debug
    )


def stop():
    global _adapter, _crew
    if _adapter is not None:
        try:
            _adapter.stop()
        except Exception:
            pass
    _adapter, _crew = None, None


atexit.register(stop)


def _history_text(session_id):
    turns = CHAT_HISTORY.get(session_id, [])[-MAX_TURNS * 2:]
    if not turns:
        return "No previous conversation."
    return "\n".join(f"{who}: {text}" for who, text in turns)


def ask_crew(question: str, session_id: str = "default") -> str:
    start()
    history_text = _history_text(session_id)

    # NEW: INPUT guardrail. If it fails, reply politely and don't run the crew (saves time and tokens).
    ok, message = check_input(question, history_text)
    if not ok:
        return message            # blocked messages are not saved in chat history
    question = message

    with _lock:   # one question at a time through the shared crew
        result = _crew.kickoff(
            inputs={"history": history_text, "question": question}
        )
    answer = getattr(result, "raw", None) or str(result)

    # NEW: OUTPUT guardrail (last check before the answer goes to the customer)
    answer = clean_output(answer, question)

    history = CHAT_HISTORY.setdefault(session_id, [])
    history += [("Customer", question), ("Agent", answer)]
    return answer


def clear_history(session_id: str) -> None:
    """Used by the Clear chat button."""
    CHAT_HISTORY.pop(session_id, None)


if __name__ == "__main__":       # python -m crew.crew
    start()
    print("ShopEase test chat. Type 'exit' to quit.")
    while (q := input("\nYou: ").strip()).lower() != "exit":
        print("Agent:", ask_crew(q, "cli"))
    stop()
