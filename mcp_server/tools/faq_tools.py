"""
FAQ search tool (runs INSIDE the MCP server process).

- The FAISS index is loaded ONCE at server start (see server.py).
- If the FAQ does not answer the question, this tool sends the escalation
  email ITSELF (automatic), so escalation never depends on the LLM remembering.
"""
import inspect
import warnings
from pathlib import Path

from dotenv import load_dotenv
from langchain_community.vectorstores import FAISS
from langchain_openai import ChatOpenAI, OpenAIEmbeddings

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parents[2]
VECTOR_DIR = ROOT / "vector_store"
load_dotenv(ROOT / ".env")

MIN_SIMILARITY = 0.30     # below this the FAQ chunk is clearly unrelated

_faq_db = None
_checker = None


def load_faq_index():
    """Load the saved FAISS index from vector_store/ (only the first time)."""
    global _faq_db, _checker
    if _faq_db is None:
        embeddings = OpenAIEmbeddings(
            model="text-embedding-3-small",
            check_embedding_ctx_length=False,   # skips tiktoken (a common Windows hang)
            timeout=20,
            max_retries=2,
        )
        _faq_db = FAISS.load_local(str(VECTOR_DIR), embeddings, allow_dangerous_deserialization=True)
        _checker = ChatOpenAI(model="gpt-4o-mini", temperature=0, timeout=20, max_retries=1)
    return _faq_db


def _faq_answers(question: str, faq_text: str) -> bool:
    """Ask the LLM a simple YES/NO: does this FAQ text really answer the question?"""
    reply = _checker.invoke(
        "You check a shop's FAQ. Answer only YES or NO.\n"
        "Does the FAQ text below clearly answer the customer's question?\n\n"
        f"Question: {question}\n\nFAQ text:\n{faq_text}"
    )
    return reply.content.strip().upper().startswith("YES")


def _escalate(question: str) -> str:
    """Call send_escalation_email from email_tools, whatever its parameter names are."""
    from mcp_server.tools.email_tools import send_escalation_email

    kwargs = {}
    for name, param in inspect.signature(send_escalation_email).parameters.items():
        n = name.lower()
        if any(w in n for w in ("question", "query", "issue", "message", "body", "detail", "text", "subject")):
            kwargs[name] = question
        elif param.default is not inspect.Parameter.empty:
            continue                                   # keep your own default value
        elif any(w in n for w in ("customer", "name", "user", "session")):
            kwargs[name] = "ShopEase website customer"
        else:
            kwargs[name] = question
    try:
        return str(send_escalation_email(**kwargs))
    except Exception as e:
        return f"FAILED to send escalation email: {e}"


def search_faq(question: str) -> str:
    """Search the ShopEase FAQ (shipping, delivery, returns, refunds, payments, warranty,
    account help). If the FAQ cannot answer, the question is AUTOMATICALLY escalated
    to the human support team by email."""
    results = load_faq_index().similarity_search_with_score(question, k=3)
    # FAISS gives squared L2 distance; for OpenAI vectors cosine similarity = 1 - d/2
    good = [doc for doc, dist in results if 1 - float(dist) / 2 >= MIN_SIMILARITY]
    faq_text = "\n\n---\n\n".join(d.page_content for d in good)

    if good and _faq_answers(question, faq_text):
        return "FAQ_ANSWER:\n" + faq_text

    status = _escalate(question)
    return (
        "NO_FAQ_MATCH: the FAQ does not answer this question.\n"
        f"ESCALATION EMAIL ALREADY SENT to the human support team (result: {status}).\n"
        "Do NOT call send_escalation_email again. Tell the customer politely that you could not "
        "find this in our policies, that their question has been forwarded to our support team, "
        "and that the team will contact them within 24 hours. Do not make up an answer."
    )
