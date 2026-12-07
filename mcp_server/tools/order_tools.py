from pathlib import Path
import pandas as pd

DATA = Path(__file__).resolve().parents[2] / "data"

def get_order_details(order_id: str) -> str:
    """Get status, tracking ID and delivery date for an order (example: ORD1001)."""
    df = pd.read_excel(DATA / "orders.xlsx")
    match = df[df["order_id"].str.upper() == order_id.upper()]
    if match.empty:
        return f"No order found with ID {order_id}. Please check the order ID."
    return match.iloc[0].to_string()