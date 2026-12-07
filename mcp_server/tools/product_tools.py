from pathlib import Path
import pandas as pd

DATA = Path(__file__).resolve().parents[2] / "data"

def search_products(query: str) -> str:
    """Search products by name, category or description. Use 'all' to list everything."""
    df = pd.read_excel(DATA / "products.xlsx")
    if query.lower() != "all":
        mask = df.apply(lambda r: query.lower() in f"{r['name']} {r['category']} {r['description']}".lower(), axis=1)
        df = df[mask]
    if df.empty:
        return f"Sorry, no products found for '{query}'."
    return df.to_string(index=False)