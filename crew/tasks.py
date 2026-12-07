"""Builds the task from crew/config/tasks.yaml (no agent: the manager delegates it)."""
from pathlib import Path

import yaml
from crewai import Task

CONFIG = Path(__file__).parent / "config" / "tasks.yaml"


# Extra rules so cart answers are always correct
CART_RULES = """

Cart rules (always follow):
- Only add the exact products the customer asked for. If they ask for a category
  (for example "electronics items"), FIRST call list_products_by_category and add ONLY the IDs it returns.
- Never guess product IDs. Get them from list_products_by_category or search_products.
- After adding, check the category shown in each "JUST ADDED NOW" line. If an item does not match
  what the customer asked for, remove it with remove_from_cart and add the right one.
- If the customer did not say a quantity, add 1 of each.
- Always add products using their product ID.
- In the reply, clearly separate "Just added" items from items that were "Already in your cart".
- Copy item lines and the cart total EXACTLY from the tool output. Never calculate totals yourself.
"""


def build_task():
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["handle_query"]
    return Task(description=cfg["description"] + CART_RULES, expected_output=cfg["expected_output"])
