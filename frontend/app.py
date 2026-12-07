"""
ShopEase Customer Support - Streamlit UI
Run:  streamlit run frontend/app.py
"""
import uuid
from datetime import datetime
from pathlib import Path

import requests
import streamlit as st
import streamlit.components.v1 as components

API = "http://127.0.0.1:8000"
st.set_page_config(page_title="ShopEase Support", page_icon="🛍️", layout="wide")

css = (Path(__file__).parent / "styles.css").read_text(encoding="utf-8")
st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)

WELCOME = ("Hello! I'm your ShopEase support assistant. I can help you find products, "
           "manage your cart, track orders, and answer questions about returns, refunds and shipping. "
           "How can I help you today?")
QUICK_ASKS = {
    "📦 Track order": "Where is my order ORD1001?",
    "↩️ Return policy": "What is your return policy?",
    "🛒 View my cart": "What is in my cart?",
    "💳 Payment options": "Which payment methods do you accept?",
}


def now():
    return datetime.now().strftime("%I:%M %p").lstrip("0")


def new_session():
    st.session_state.session_id = str(uuid.uuid4())[:8]
    st.session_state.messages = [{"role": "assistant", "content": WELCOME, "time": now()}]
    st.session_state.pending = None        # question waiting for an answer


if "session_id" not in st.session_state:
    new_session()


def api_get(path):
    try:
        return requests.get(f"{API}{path}", timeout=30).json()
    except Exception:
        st.error("The backend is not running. Start it with:  uvicorn backend.main:app --port 8000")
        st.stop()


def send(question=None, audio=None):
    """Show the customer's message at once, then fetch the answer on the next run."""
    st.session_state.pending = {"question": question, "audio": audio}
    if question:
        st.session_state.messages.append({"role": "user", "content": question, "time": now()})
    st.rerun()


# ================= TOP BAR =================
cart = api_get("/cart")
st.markdown(f"""
<div class="topbar">
  <div class="brand">
    <div class="logo">S</div>
    <div><div class="brand-name">Shop<span>Ease</span></div>
         <div class="brand-sub">Customer Support Center</div></div>
  </div>
  <div class="top-right">
    <span class="pill pill-online"><span class="dot"></span>Agents online</span>
    <span class="pill">🛒 {len(cart['items'])} items · Rs {cart['total']:,.0f}</span>
  </div>
</div>""", unsafe_allow_html=True)

left, right = st.columns([1, 3], gap="medium")

# ================= LEFT: PRODUCT CATALOG =================
with left:
    with st.container(key="catalog"):
        # NEW: cart panel with remove buttons
        with st.expander(f"🛒 Your cart ({len(cart['items'])})", expanded=False):
            if not cart["items"]:
                st.caption("Your cart is empty.")
            for i, item in enumerate(cart["items"]):
                c_info, c_btn = st.columns([5, 1], vertical_alignment="center")
                c_info.markdown(f"""<div class="prod"><div class="prod-name">{item.get('name', item.get('product_id', ''))}</div>
                <div class="prod-meta">Qty {int(item.get('quantity', 1))} · <b>Rs {float(item.get('subtotal', 0)):,.0f}</b></div></div>""",
                                unsafe_allow_html=True)
                if c_btn.button("➖", key=f"rm_{i}_{item['product_id']}", help="Remove one"):
                    res = requests.post(f"{API}/cart/remove",
                                        params={"product_id": item["product_id"], "quantity": 1}).json()
                    st.toast(res.get("message", "Removed"), icon="🗑️")
                    st.rerun()
            if cart["items"]:
                st.markdown(f"**Total: Rs {cart['total']:,.0f}**")
        st.markdown('<div class="section-title">Product catalog</div>', unsafe_allow_html=True)
        products = api_get("/products")
        search = st.text_input("Search", placeholder="Search products...", label_visibility="collapsed")
        categories = ["All categories"] + sorted({str(p["category"]) for p in products})
        cat_choice = st.selectbox("Category", categories, label_visibility="collapsed")
        if cat_choice != "All categories":
            products = [p for p in products if p["category"] == cat_choice]
        if search:
            products = [p for p in products if search.lower() in str(p["name"]).lower()]

        for p in products:
            info, add = st.columns([5, 1], vertical_alignment="center")
            in_stock = p["stock"] > 0
            info.markdown(f"""
            <div class="prod">
              <div class="prod-name">{p['name']}</div>
              <div class="prod-meta">{p['category']} · <b>Rs {p['price']:,}</b>
                <span class="{'ok' if in_stock else 'out'}">{'In stock' if in_stock else 'Out of stock'}</span></div>
            </div>""", unsafe_allow_html=True)
            if add.button("➕", key=f"add_{p['product_id']}", disabled=not in_stock,
                          help=f"Add {p['name']} to cart"):
                res = requests.post(f"{API}/cart/add", params={"product_id": p["product_id"]}).json()
                st.toast(res.get("message", "Added to cart"), icon="🛒")
                st.rerun()

# ================= RIGHT: SUPPORT CHAT =================
with right:
    head, clear_col = st.columns([5, 1], vertical_alignment="center")
    head.markdown("""
    <div class="chat-head">
      <div class="agent-avatar">🎧</div>
      <div><div class="chat-title">ShopEase Support Assistant</div>
           <div class="chat-sub">AI support team · Orders, cart, returns & FAQs</div></div>
    </div>""", unsafe_allow_html=True)
    if clear_col.button("🗑️ Clear chat", use_container_width=True, type="secondary"):
        try:
            requests.post(f"{API}/chat/clear", data={"session_id": st.session_state.session_id}, timeout=10)
        except Exception:
            pass
        new_session()
        st.rerun()

    # Quick questions
    qcols = st.columns(len(QUICK_ASKS))
    for col, (label, q) in zip(qcols, QUICK_ASKS.items()):
        if col.button(label, use_container_width=True, disabled=st.session_state.pending is not None):
            send(question=q)

    # Messages (no fixed-height box -> only ONE page scrollbar)
    for m in st.session_state.messages:
        avatar = ":material/person:" if m["role"] == "user" else ":material/support_agent:"
        with st.chat_message(m["role"], avatar=avatar):
            st.markdown(m["content"])
            st.markdown(f'<div class="msg-time">{m.get("time", "")}</div>', unsafe_allow_html=True)

    # Answer the pending question
    if st.session_state.pending is not None:
        job = st.session_state.pending
        with st.chat_message("assistant", avatar=":material/support_agent:"):
            with st.spinner("Support agent is typing..."):
                try:
                    if job["audio"] is not None:
                        r = requests.post(f"{API}/voice",
                                          files={"audio": ("voice.wav", job["audio"], "audio/wav")},
                                          data={"session_id": st.session_state.session_id}, timeout=300)
                    else:
                        r = requests.post(f"{API}/chat", json={"question": job["question"],
                                          "session_id": st.session_state.session_id}, timeout=300)
                    r.raise_for_status()
                    data = r.json()
                    answer = data["answer"]
                    if job["audio"] is not None:
                        st.session_state.messages.append(
                            {"role": "user", "content": data["question"], "time": now()})
                except Exception as e:
                    answer = f"Sorry, something went wrong. Please try again. ({e})"
        st.session_state.messages.append({"role": "assistant", "content": answer, "time": now()})
        st.session_state.pending = None
        st.rerun()

# Text box pinned to the bottom of the page
# Text box + mic button TOGETHER in one chat box, pinned to the bottom
# (needs a recent Streamlit:  pip install -U streamlit)
prompt = st.chat_input("Type your message or tap the mic... e.g. Where is my order ORD1001?",
                       accept_audio=True, disabled=st.session_state.pending is not None)
if prompt:
    if prompt.audio is not None:                 # customer recorded a voice message
        send(audio=prompt.audio.getvalue())
    elif prompt.text.strip():                    # customer typed a message
        send(question=prompt.text.strip())

# Auto-scroll to the newest message (only once the conversation has started)
if len(st.session_state.messages) > 1:
    components.html("""<script>
const d = window.parent.document;
const box = d.querySelector('[data-testid="stMain"]') || d.querySelector('section.main');
if (box) box.scrollTo({top: box.scrollHeight, behavior: 'smooth'});
</script>""", height=0)
