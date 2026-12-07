"""
Cart tools: add, view and REMOVE items. Everything is saved in data/cart.xlsx.
A product can be given by its ID (P101) or by its name ("wireless earbuds").
"""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
PRODUCTS = ROOT / "data" / "products.xlsx"
CART = ROOT / "data" / "cart.xlsx"
CART_COLUMNS = ["product_id", "name", "price", "quantity", "subtotal"]


ID_NAMES = ["product_id", "productid", "id", "product_code", "sku"]
NAME_NAMES = ["name", "product_name", "productname", "product", "item", "title"]
QTY_NAMES = ["quantity", "qty", "count", "units"]


def _pick(df: pd.DataFrame, options: list[str]):
    """Return the first column whose (lower-case) name is in options."""
    cols = {str(c).strip().lower(): c for c in df.columns}
    return next((cols[o] for o in options if o in cols), None)


def _load_cart() -> pd.DataFrame:
    """Read cart.xlsx in ANY older format and convert it to
    product_id, name, price, quantity, subtotal (name + price come from products.xlsx)."""
    if not CART.exists():
        return pd.DataFrame(columns=CART_COLUMNS)
    raw = pd.read_excel(CART)
    if raw.empty:
        return pd.DataFrame(columns=CART_COLUMNS)

    products = pd.read_excel(PRODUCTS)
    products["product_id"] = products["product_id"].astype(str)
    id_col, name_col, qty_col = _pick(raw, ID_NAMES), _pick(raw, NAME_NAMES), _pick(raw, QTY_NAMES)

    rows = []
    for _, r in raw.iterrows():
        match = pd.DataFrame()
        if id_col is not None:
            match = products[products["product_id"] == str(r[id_col]).strip()]
        if match.empty and name_col is not None:
            match = _match(products, r[name_col])
        if match.empty:
            continue                                   # unknown product -> skip
        qty = pd.to_numeric(r[qty_col], errors="coerce") if qty_col is not None else 1
        qty = 1 if pd.isna(qty) or qty < 1 else int(qty)
        p = match.iloc[0]
        rows.append({"product_id": p["product_id"], "name": p["name"],
                     "price": float(p["price"]), "quantity": qty})

    if not rows:
        return pd.DataFrame(columns=CART_COLUMNS)
    cart = (pd.DataFrame(rows)
            .groupby(["product_id", "name", "price"], as_index=False, sort=False)["quantity"].sum())
    cart["subtotal"] = cart["price"] * cart["quantity"]
    return cart[CART_COLUMNS]


def load_cart_records() -> dict:
    """Used by the backend /cart endpoint."""
    cart = _load_cart()
    return {"items": cart.to_dict(orient="records"), "total": round(float(cart["subtotal"].sum()), 2)}


def _save_cart(df: pd.DataFrame) -> str | None:
    """Save the cart. Returns an error message if the file is open in Excel."""
    try:
        df.to_excel(CART, index=False)
        return None
    except PermissionError:
        return "Could not update the cart because cart.xlsx is open in Excel. Please close it and try again."


def _match(df: pd.DataFrame, key: str) -> pd.DataFrame:
    """Find ONE product by ID or name (ignoring case). Strict on purpose, so the
    agent can never add a wrong product:
    1) exact product ID  2) exact name  3) name contains the text, only if exactly 1 product matches."""
    key = str(key).strip().lower()
    by_id = df[df["product_id"].astype(str).str.lower() == key]
    if not by_id.empty:
        return by_id
    names = df["name"].astype(str).str.lower()
    exact = df[names == key]
    if not exact.empty:
        return exact
    if len(key) < 3:
        return df.iloc[0:0]
    partial = df[names.str.contains(key, regex=False)]
    return partial if len(partial) == 1 else df.iloc[0:0]


def _cart_lines(cart: pd.DataFrame) -> str:
    if cart.empty:
        return "Your cart is empty."
    lines = [f"- {r['name']} ({r['product_id']}): {int(r['quantity'])} x Rs {r['price']:,.0f} = Rs {r['subtotal']:,.0f}"
             for _, r in cart.iterrows()]
    return "\n".join(lines) + f"\nCart total: Rs {cart['subtotal'].sum():,.0f}"


def add_to_cart(product_id: str, quantity: int = 1) -> str:
    """Add a product to the customer's cart. product_id can be the product ID
    (e.g. P101) or the product name. quantity defaults to 1."""
    quantity = max(int(quantity), 1)
    product = _match(pd.read_excel(PRODUCTS), product_id)
    if product.empty:
        return (f"NOT ADDED: no single product matches '{product_id}'. "
                "Use search_products to find the exact product ID, then call add_to_cart with that ID.")
    p = product.iloc[0]
    if int(p.get("stock", 1)) <= 0:
        return f"Sorry, {p['name']} is out of stock right now."

    cart = _load_cart()
    row = cart["product_id"].astype(str) == str(p["product_id"])
    if row.any():
        cart.loc[row, "quantity"] = cart.loc[row, "quantity"].astype(int) + quantity
    else:
        new = {"product_id": p["product_id"], "name": p["name"], "price": float(p["price"]),
               "quantity": quantity, "subtotal": 0}
        cart = pd.concat([cart, pd.DataFrame([new])], ignore_index=True)
    cart["subtotal"] = cart["price"].astype(float) * cart["quantity"].astype(int)

    if err := _save_cart(cart):
        return err
    return (f"JUST ADDED NOW: {quantity} x {p['name']} ({p['product_id']}, category: {p.get('category', '')}) "
            f"at Rs {float(p['price']):,.0f} each.\n\n"
            f"FULL CART NOW (includes items that were already in the cart before):\n{_cart_lines(cart)}")


def remove_from_cart(product_id: str, quantity: int = 0) -> str:
    """Remove a product from the customer's cart. product_id can be the product ID
    (e.g. P101) or the product name. quantity = how many to remove;
    0 (the default) removes the product completely."""
    cart = _load_cart()
    if cart.empty:
        return "Your cart is already empty."
    item = _match(cart, product_id)
    if item.empty:
        return f"'{product_id}' is not in your cart."
    idx = item.index[0]
    name = cart.at[idx, "name"]
    current = int(cart.at[idx, "quantity"])
    quantity = int(quantity)

    if quantity <= 0 or quantity >= current:
        cart = cart.drop(index=idx).reset_index(drop=True)
        msg = f"Removed {name} from your cart."
    else:
        cart.at[idx, "quantity"] = current - quantity
        cart.at[idx, "subtotal"] = float(cart.at[idx, "price"]) * (current - quantity)
        msg = f"Removed {quantity} x {name}. {current - quantity} left in your cart."

    if err := _save_cart(cart):
        return err
    return f"{msg}\n\nFULL CART NOW:\n{_cart_lines(cart)}"


def view_cart() -> str:
    """Show all items in the customer's cart with quantities and the total price."""
    return "Your cart:\n" + _cart_lines(_load_cart())
