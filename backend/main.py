"""
ShopEase FastAPI backend.
Run:  uvicorn backend.main:app --port 8000
"""
from contextlib import asynccontextmanager
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool

from backend.schemas import ChatRequest, ChatResponse
from backend.voice import speech_to_text
from crew import crew as shop_crew
from mcp_server.tools.cart_tools import add_to_cart, load_cart_records, remove_from_cart
from mcp_server.tools.order_tools import get_order_details

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # NEW: start the MCP server + crew ONCE when the backend starts
    print("[backend] Starting MCP server and crew... (first time takes ~20-40 s)")
    await run_in_threadpool(shop_crew.start)
    print("[backend] Ready!")
    yield
    shop_crew.stop()


app = FastAPI(title="ShopEase Support API", lifespan=lifespan)


@app.get("/")
def home():
    return {"status": "ok", "message": "ShopEase backend is running"}


@app.get("/products")
def products():
    df = pd.read_excel(DATA / "products.xlsx").fillna("")
    return df.to_dict(orient="records")


@app.get("/cart")
def cart():
    # works with old and new cart.xlsx formats (fills name/price from products.xlsx)
    return load_cart_records()


@app.post("/cart/add")
def cart_add(product_id: str):
    result = add_to_cart(product_id)
    return result if isinstance(result, dict) else {"message": str(result)}


# NEW: used by the remove button in the UI
@app.post("/cart/remove")
def cart_remove(product_id: str, quantity: int = 0):
    return {"message": remove_from_cart(product_id, quantity)}


@app.get("/orders/{order_id}")
def order(order_id: str):
    return {"order_id": order_id, "details": get_order_details(order_id)}


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    try:
        answer = shop_crew.ask_crew(req.question, req.session_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    return ChatResponse(answer=answer, question=req.question)


# NEW: Clear chat button calls this
@app.post("/chat/clear")
def chat_clear(session_id: str = Form(...)):
    shop_crew.clear_history(session_id)
    return {"message": "Chat cleared"}


@app.post("/voice", response_model=ChatResponse)
def voice(audio: UploadFile = File(...), session_id: str = Form(...)):
    question = speech_to_text(audio.file.read(), audio.filename or "voice.wav")
    if not question:
        raise HTTPException(status_code=400, detail="Could not hear any speech.")
    answer = shop_crew.ask_crew(question, session_id)
    return ChatResponse(answer=answer, question=question)
