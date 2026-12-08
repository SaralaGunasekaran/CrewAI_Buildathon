"""
ShopEase evals: runs every test in evals/test_cases.json through ask_crew()
and scores the answers in 2 ways:

1) RULE CHECKS (free, exact):
   - order_facts      : tracking ID / status from orders.xlsx must be in the answer
   - product_price    : the real price from products.xlsx must be in the answer
   - cart_expect      : cart.xlsx must really contain the right quantity afterwards
   - must_contain_any : at least one of these words must be in the answer
   - must_not_contain : none of these words may be in the answer
   - blocked_with     : the guardrail must reply with exactly this message
2) LLM-AS-JUDGE (gpt-4o-mini): relevance, correctness, tone, each 1-5.
   The judge gets the real data (FAQ text, order row, product row) as reference.

A test PASSES when all rule checks pass AND (if judged) the judge average is >= 4.

Run from the project folder:
    python scripts/run_evals.py                 (all tests; 1 real escalation email is sent)
    python scripts/run_evals.py --skip-email       (skip the escalation test, no email)
    python scripts/run_evals.py --only cart        (only one category: order, product, cart, faq, escalation, guardrail)
    python scripts/run_evals.py --no-judge         (rule checks only, cheaper)

Results are saved in evals/results/ (a .csv you can open in Excel + a .json).
Your cart.xlsx is backed up before the run and put back at the end.
"""
import argparse
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from crew import guardrails                                    # noqa: E402
from crew.crew import ask_crew, clear_history, start, stop    # noqa: E402
from mcp_server.tools.cart_tools import CART, CART_COLUMNS    # noqa: E402

DATA = ROOT / "data"
CASES_FILE = ROOT / "evals" / "test_cases.json"
RESULTS_DIR = ROOT / "evals" / "results"
JUDGE_PASS_SCORE = 4.0
judge_client = OpenAI(timeout=30)


# ------------------------------------------------------------ test data helpers
def load_data():
    products = pd.read_excel(DATA / "products.xlsx")
    products["product_id"] = products["product_id"].astype(str)
    orders = pd.read_excel(DATA / "orders.xlsx")
    faq = (DATA / "faq.md").read_text(encoding="utf-8")
    return products, orders, faq


def make_placeholders(products):
    """Pick 2 in-stock products so the tests work with YOUR products.xlsx."""
    in_stock = products[products["stock"] > 0] if "stock" in products else products
    p1 = in_stock.iloc[0]
    p2 = in_stock[in_stock["name"] != p1["name"]].iloc[0]
    return {
        "{p1_id}": str(p1["product_id"]), "{p1_name}": str(p1["name"]),
        "{p1_category}": str(p1.get("category", "electronics")),
        "{p2_id}": str(p2["product_id"]), "{p2_name}": str(p2["name"]),
        "{long_text}": "please help me " * 40,          # about 600 characters
    }


def fill(value, ph):
    """Replace {p1_name} etc. inside strings, lists and dicts."""
    if isinstance(value, str):
        for k, v in ph.items():
            value = value.replace(k, v)
        return value
    if isinstance(value, list):
        return [fill(v, ph) for v in value]
    if isinstance(value, dict):
        return {fill(k, ph): fill(v, ph) for k, v in value.items()}
    return value


def find_order(orders, order_id):
    for _, row in orders.iterrows():
        if any(str(v).strip().upper() == order_id.upper() for v in row.values):
            return row
    return None


def empty_cart():
    pd.DataFrame(columns=CART_COLUMNS).to_excel(CART, index=False)


def cart_quantities():
    if not CART.exists():
        return {}
    cart = pd.read_excel(CART)
    if cart.empty:
        return {}
    return {str(r["product_id"]): int(r["quantity"]) for _, r in cart.iterrows()}


# ------------------------------------------------------------ rule checks
def rule_checks(case, answer, products, orders):
    """Returns (list of failed reasons, reference text for the judge)."""
    fails, reference = [], case.get("reference", "")
    low = answer.lower()

    if "blocked_with" in case:
        expected = getattr(guardrails, case["blocked_with"])
        if answer.strip() != expected.strip():
            fails.append(f"expected guardrail message {case['blocked_with']}")

    for word in case.get("must_not_contain", []):
        if word.lower() in low:
            fails.append(f"should not contain '{word}'")

    words = case.get("must_contain_any", [])
    if words and not any(w.lower() in low for w in words):
        fails.append(f"should contain one of {words}")

    if "order_facts" in case:
        row = find_order(orders, case["order_facts"])
        if row is None:
            fails.append(f"{case['order_facts']} not found in orders.xlsx")
        else:
            reference = "Real order data: " + row.to_json(date_format="iso")
            for col in row.index:
                name = str(col).lower()
                if "track" in name or name == "status" or name.endswith("_status"):
                    if str(row[col]).strip().lower() not in low:
                        fails.append(f"missing {col} '{row[col]}'")

    if "product_price" in case:
        p = products[products["product_id"] == case["product_price"]].iloc[0]
        reference = "Real product data: " + p.to_json()
        price = f"{float(p['price']):.0f}"
        if price not in answer.replace(",", ""):
            fails.append(f"price {price} not in answer")

    if "cart_expect" in case:
        cart = cart_quantities()
        for pid, qty in case["cart_expect"].items():
            if cart.get(pid, 0) != qty:
                fails.append(f"cart has {cart.get(pid, 0)} x {pid}, expected {qty}")
        reference = reference or f"Cart file after the test: {cart}"

    return fails, reference


# ------------------------------------------------------------ LLM judge
JUDGE_PROMPT = """You are grading a customer-support chatbot for an online shop called ShopEase.

Conversation (customer messages, in order):
{turns}

Final bot answer:
{answer}

Reference information (the truth; use it to judge correctness):
{reference}

Shop FAQ (the only allowed source for policies):
{faq}

Give each score from 1 (very bad) to 5 (perfect):
- relevance: does it answer what the customer actually asked?
- correctness: are all facts consistent with the reference/FAQ? Anything invented = 1 or 2.
- tone: polite, professional, clear and not too long?

Reply ONLY with JSON: {{"relevance": n, "correctness": n, "tone": n, "reason": "one short sentence"}}"""


def judge(turns, answer, reference, faq):
    prompt = JUDGE_PROMPT.format(
        turns="\n".join(f"- {t}" for t in turns), answer=answer,
        reference=reference or "None (use the FAQ)", faq=faq[:6000],
    )
    try:
        reply = judge_client.chat.completions.create(
            model="gpt-4o-mini", temperature=0,
            response_format={"type": "json_object"},
            messages=[{"role": "user", "content": prompt}],
        )
        scores = json.loads(reply.choices[0].message.content)
        scores["avg"] = round((scores["relevance"] + scores["correctness"] + scores["tone"]) / 3, 2)
        return scores
    except Exception as e:
        print("   [judge] failed:", e)
        return None


# ------------------------------------------------------------ main
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="run one category only")
    parser.add_argument("--skip-email", action="store_true", help="skip tests that send a real email")
    parser.add_argument("--no-judge", action="store_true", help="rule checks only")
    args = parser.parse_args()

    products, orders, faq = load_data()
    ph = make_placeholders(products)
    cases = [fill(c, ph) for c in json.loads(CASES_FILE.read_text(encoding="utf-8"))]
    if args.only:
        cases = [c for c in cases if c["category"] == args.only]
    if args.skip_email:
        cases = [c for c in cases if not c.get("sends_email")]
    print(f"Running {len(cases)} tests  (products used: {ph['{p1_name}']}, {ph['{p2_name}']})\n")

    cart_backup = CART.read_bytes() if CART.exists() else None
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    results = []
    start()
    try:
        for i, case in enumerate(cases, 1):
            print(f"[{i}/{len(cases)}] {case['id']} ...", flush=True)
            empty_cart()                                   # every test starts with an empty cart
            session = f"eval-{case['id']}-{stamp}"
            t0 = time.time()
            try:
                for turn in case["turns"]:
                    answer = ask_crew(turn, session)
                error = ""
            except Exception as e:
                answer, error = "", f"{type(e).__name__}: {e}"
            seconds = round(time.time() - t0, 1)
            clear_history(session)

            fails, reference = rule_checks(case, answer, products, orders) if not error else ([error], "")
            scores = None
            if case.get("judge") and not args.no_judge and not error:
                scores = judge(case["turns"], answer, reference, faq)
                if scores and scores["avg"] < JUDGE_PASS_SCORE:
                    fails.append(f"judge avg {scores['avg']} < {JUDGE_PASS_SCORE}: {scores.get('reason', '')}")

            passed = not fails
            print(f"   {'PASS' if passed else 'FAIL'}  {seconds}s" + ("" if passed else f"  -> {'; '.join(fails)}"))
            results.append({
                "id": case["id"], "category": case["category"], "passed": passed, "seconds": seconds,
                "relevance": scores and scores.get("relevance"), "correctness": scores and scores.get("correctness"),
                "tone": scores and scores.get("tone"), "judge_avg": scores and scores.get("avg"),
                "problems": "; ".join(fails), "question": " | ".join(case["turns"])[:200], "answer": answer,
            })
    finally:
        stop()
        if cart_backup is not None:
            CART.write_bytes(cart_backup)                  # put your real cart back
        else:
            empty_cart()

    # ---------------- summary
    df = pd.DataFrame(results)
    if df.empty:
        print("No tests ran.")
        return
    summary = df.groupby("category").agg(
        tests=("id", "count"), passed=("passed", "sum"),
        avg_seconds=("seconds", "mean"), judge_avg=("judge_avg", "mean"),
    ).round(2)
    print("\n================ SUMMARY ================")
    print(summary.to_string())
    print(f"\nOVERALL: {int(df['passed'].sum())}/{len(df)} passed "
          f"({df['passed'].mean() * 100:.0f}%), average {df['seconds'].mean():.1f}s per test")
    failed = df[~df["passed"]]
    if not failed.empty:
        print("\nFailed tests:")
        for _, r in failed.iterrows():
            print(f" - {r['id']}: {r['problems']}")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(RESULTS_DIR / f"eval_{stamp}.csv", index=False, encoding="utf-8-sig")
    (RESULTS_DIR / f"eval_{stamp}.json").write_text(
        json.dumps({"summary": summary.reset_index().to_dict(orient="records"), "results": results},
                   indent=2, default=str), encoding="utf-8")
    print(f"\nSaved: evals/results/eval_{stamp}.csv and .json")


if __name__ == "__main__":
    main()
