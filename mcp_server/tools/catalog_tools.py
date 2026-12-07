"""Catalog tool: list the exact products (with IDs) in a category, e.g. Electronics."""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
PRODUCTS = ROOT / "data" / "products.xlsx"


def list_products_by_category(category: str) -> str:
    """List every product in a category (for example Electronics, Fashion, Sports)
    with its exact product ID, name, price and stock. Use this BEFORE adding
    'all electronics items' or similar to the cart, and add only these IDs."""
    df = pd.read_excel(PRODUCTS)
    cats = df["category"].astype(str)
    picked = df[cats.str.lower() == category.strip().lower()]
    if picked.empty:
        picked = df[cats.str.lower().str.contains(category.strip().lower(), regex=False)]
    if picked.empty:
        return f"No category called '{category}'. Available categories: {', '.join(sorted(cats.unique()))}"
    lines = [f"- {r['product_id']}: {r['name']} | Rs {float(r['price']):,.0f} | stock {int(r['stock'])}"
             for _, r in picked.iterrows()]
    return f"Products in {picked.iloc[0]['category']} (add ONLY these IDs):\n" + "\n".join(lines)
