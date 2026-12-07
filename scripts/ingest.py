"""Builds a FAISS vector DB from data/faq.md using LangChain.
Builds only once. Next time it just loads the saved index.
Run with --force to rebuild after editing the FAQ."""
import sys
from pathlib import Path
from dotenv import load_dotenv
from langchain_openai import OpenAIEmbeddings
from langchain_community.vectorstores import FAISS
from langchain_text_splitters import MarkdownHeaderTextSplitter

ROOT = Path(__file__).resolve().parent.parent
FAQ_FILE = ROOT / "data" / "faq.md"
STORE = ROOT / "vector_store"

load_dotenv(ROOT / ".env")  # loads OPENAI_API_KEY
embeddings = OpenAIEmbeddings(model="text-embedding-3-small")


def build_vector_db():
    """Read the FAQ, split it into Q&A chunks, embed them and save to FAISS."""
    text = FAQ_FILE.read_text(encoding="utf-8")

    # Every '## Question' and its answer becomes one chunk
    splitter = MarkdownHeaderTextSplitter(
        headers_to_split_on=[("##", "question")], strip_headers=False
    )
    docs = splitter.split_text(text)

    db = FAISS.from_documents(docs, embeddings)
    db.save_local(str(STORE))
    print(f"Built and saved {len(docs)} FAQ chunks to {STORE}")
    return db


def get_vector_db(force: bool = False):
    """Load the saved index if it exists, otherwise build it once."""
    if not force and (STORE / "index.faiss").exists():
        print("Loading saved FAISS index (no re-embedding)")
        return FAISS.load_local(
            str(STORE), embeddings, allow_dangerous_deserialization=True
        )
    return build_vector_db()


if __name__ == "__main__":
    db = get_vector_db(force="--force" in sys.argv)

    print("\nTest search: 'how many days for refund?'")
    for doc in db.similarity_search("how many days for refund?", k=3):
        print("  -", doc.page_content.splitlines()[0])