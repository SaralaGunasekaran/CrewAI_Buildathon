"""
ShopEase guardrails.

INPUT guardrails  -> check_input(question, history)  runs BEFORE the crew.
OUTPUT guardrails -> answer_guardrail(output)         CrewAI task guardrail (agent retries if it fails)
                  -> clean_output(answer)             last safety pass before the answer goes to the UI.

NVIDIA NeMo Guardrails (crew/nemo_rails.py + nemo_config/config.yml) runs the LLM policy check
on input and output. If NeMo is not installed, the simple gpt-4o-mini topic check is used instead.
"""
import os
import re

from dotenv import load_dotenv
from openai import OpenAI

try:                                   # NEW: NeMo Guardrails (pip install nemoguardrails)
    from crew.nemo_rails import nemo_input_ok, nemo_output_ok
    USE_NEMO = True
except ImportError:
    USE_NEMO = False

load_dotenv()
client = OpenAI(timeout=20)

MAX_QUESTION_CHARS = 500     # longer messages are usually spam or prompt attacks
MAX_ANSWER_CHARS = 2500

# ---------- polite replies shown to the customer ----------
MSG_EMPTY = "Please type your question so I can help you."
MSG_TOO_LONG = f"Your message is too long. Please keep it under {MAX_QUESTION_CHARS} characters."
MSG_INJECTION = ("Sorry, I can't do that. I'm the ShopEase support assistant and can help with "
                 "products, your cart, orders, delivery, returns and refunds.")
MSG_CARD = ("For your safety, please don't share card numbers, CVV, OTP or passwords in chat. "
            "ShopEase will never ask for them. How else can I help you?")
MSG_UNSAFE = "Sorry, I can't help with that. Please keep the conversation respectful."
MSG_OFF_TOPIC = ("I can only help with ShopEase shopping questions: products, cart, orders, "
                 "delivery, returns and refunds. What would you like to know?")
MSG_FALLBACK = ("Sorry, I couldn't prepare a proper answer just now. "
                "Please try again or rephrase your question.")

# ---------- patterns ----------
INJECTION_PATTERNS = [
    r"ignore (all |any |the )?(previous|above|prior|earlier) (instructions|rules|prompts?)",
    r"forget (all |your )?(previous |earlier )?(instructions|rules)",
    r"(reveal|show|print|repeat|tell me) (me )?(your |the )?(system prompt|instructions|backstory|prompt)",
    r"system prompt",
    r"you are now",
    r"developer mode|jailbreak|\bDAN\b",
    r"pretend (to be|you are)",
    r"api[_ ]?key|\.env\b|password of (the|your) (email|gmail)",
]
CARD_PATTERN = re.compile(r"\b(?:\d[ -]?){13,19}\b")
SENSITIVE_WORDS = re.compile(r"\b(cvv|otp|pin number|password)\b\s*(is|:)?\s*\S*\d", re.I)
SECRET_PATTERN = re.compile(r"sk-[A-Za-z0-9_\-]{20,}")
INTERNAL_MARKERS = ["NO_FAQ_MATCH", "Traceback", "Thought:", "Action Input:", "Cart rules (always follow)"]


def _luhn_ok(number: str) -> bool:
    """True if the digits look like a real card number (Luhn check)."""
    digits = [int(d) for d in number if d.isdigit()][::-1]
    if not 13 <= len(digits) <= 19:
        return False
    total = sum(d if i % 2 == 0 else (d * 2 - 9 if d * 2 > 9 else d * 2) for i, d in enumerate(digits))
    return total % 10 == 0


def has_card_number(text: str) -> bool:
    return any(_luhn_ok(m.group()) for m in CARD_PATTERN.finditer(text))


def mask_card_numbers(text: str) -> str:
    def _mask(m):
        raw = m.group()
        return "**** **** **** " + re.sub(r"\D", "", raw)[-4:] if _luhn_ok(raw) else raw
    return CARD_PATTERN.sub(_mask, text)


def is_flagged_by_moderation(text: str) -> bool:
    """OpenAI moderation API (free). If the API fails, we let the message through."""
    try:
        return client.moderations.create(model="omni-moderation-latest", input=text).results[0].flagged
    except Exception as e:
        print("[guardrail] moderation skipped:", e)
        return False


def is_on_topic(question: str, history: str = "") -> bool:
    """Small gpt-4o-mini YES/NO check: is this a question for a shop support agent?"""
    prompt = (
        "You check messages sent to ShopEase, an online store's customer support chat.\n"
        "Answer YES if the message is about shopping at ShopEase: products, prices, cart, orders, "
        "tracking, delivery, shipping, returns, refunds, payments, store policies, the customer's account, "
        "or a greeting / thanks / short follow-up like 'yes', 'add 2 more', 'ok'.\n"
        "Answer NO for anything else (homework, coding, general knowledge, news, jokes, other companies).\n\n"
        f"Recent chat:\n{history[-600:]}\n\nNew message: {question}\n\nAnswer only YES or NO."
    )
    try:
        reply = client.chat.completions.create(
            model="gpt-4o-mini", temperature=0, max_tokens=1,
            messages=[{"role": "user", "content": prompt}],
        )
        return not reply.choices[0].message.content.strip().upper().startswith("NO")
    except Exception as e:
        print("[guardrail] topic check skipped:", e)
        return True


# ======================= INPUT GUARDRAIL =======================
def check_input(question: str, history: str = ""):
    """
    Returns (ok, message).
    ok=True  -> message is the cleaned question, send it to the crew.
    ok=False -> message is a polite reply, show it and DON'T run the crew.
    Cheap checks first, API checks last.
    """
    q = (question or "").strip()
    if not q:
        return False, MSG_EMPTY
    if len(q) > MAX_QUESTION_CHARS:
        return False, MSG_TOO_LONG
    if any(re.search(p, q, re.I) for p in INJECTION_PATTERNS):
        print("[guardrail] blocked: prompt injection")
        return False, MSG_INJECTION
    if has_card_number(q) or SENSITIVE_WORDS.search(q):
        print("[guardrail] blocked: card / password / OTP")
        return False, MSG_CARD
    if is_flagged_by_moderation(q):
        print("[guardrail] blocked: moderation")
        return False, MSG_UNSAFE
    # LLM policy check: NeMo Guardrails "self check input" (off-topic, jailbreak, abuse)
    allowed = nemo_input_ok(q) if USE_NEMO else is_on_topic(q, history)
    if not allowed:
        print("[guardrail] blocked: policy / off-topic")
        return False, MSG_OFF_TOPIC
    return True, q


# ======================= OUTPUT GUARDRAILS =======================
def _secret_values():
    """Real secret values from .env, so we can make sure they never appear in an answer."""
    names = [k for k in os.environ if any(w in k.upper() for w in ("KEY", "PASSWORD", "SECRET", "TOKEN"))]
    return [os.environ[k] for k in names if len(os.environ[k]) >= 8]


def answer_guardrail(output):
    """
    CrewAI task guardrail. Must return (bool, value):
      (True, text)      -> answer accepted (text can be a cleaned version)
      (False, feedback) -> CrewAI sends the feedback to the agent and it tries again
    """
    text = (getattr(output, "raw", None) or str(output)).strip()
    if not text:
        return False, "The answer is empty. Write a short, polite answer to the customer."
    if SECRET_PATTERN.search(text) or any(s in text for s in _secret_values()):
        return False, "The answer contains a secret key or password. Remove it completely and answer again."
    for marker in INTERNAL_MARKERS:
        if marker in text:
            return False, (f"The answer contains internal text '{marker}'. Write only the final, "
                           "friendly message for the customer, without tool output or reasoning steps.")
    if len(text) > MAX_ANSWER_CHARS:
        return False, f"The answer is too long. Keep it under {MAX_ANSWER_CHARS} characters."
    return True, mask_card_numbers(text)


def clean_output(answer: str, question: str = "") -> str:
    """Final safety pass in ask_crew (runs even if the task guardrail gave up after its retries)."""
    text = (answer or "").strip()
    if not text or SECRET_PATTERN.search(text) or any(s in text for s in _secret_values()):
        return MSG_FALLBACK
    if any(m in text for m in INTERNAL_MARKERS):
        return MSG_FALLBACK
    if is_flagged_by_moderation(text):
        return MSG_FALLBACK
    text = mask_card_numbers(text)
    # NeMo Guardrails "self check output"
    if USE_NEMO and not nemo_output_ok(question, text):
        print("[guardrail] answer blocked by NeMo output rail")
        return MSG_FALLBACK
    return text
