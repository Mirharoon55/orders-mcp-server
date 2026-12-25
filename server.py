"""An MCP server that lets an AI assistant answer questions about a shop's orders. Read-only."""

from datetime import date, timedelta
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

import database

mcp = MCPServer(
    "orders",
    version="1.0.0",
    instructions=(
        "Read-only data about a shop. Amounts are in euros. Nothing here can change an order. "
        "If a result says more=true, it is not complete: say so, or narrow the question."
    ),
)
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)

Limit = Annotated[int, Field(ge=1, le=100, description="Maximum number of rows.")]
Status = Literal["unpaid", "paid", "shipped", "cancelled"]


class Customer(BaseModel):
    id: int
    name: str
    country: str
    email: str = Field(description="Partly hidden on purpose.")


class Customers(BaseModel):
    rows: list[Customer]
    more: bool


class Order(BaseModel):
    id: int
    created_at: str
    status: Status
    total_eur: str


class Orders(BaseModel):
    rows: list[Order]
    more: bool


class OrderLine(BaseModel):
    product: str
    quantity: int
    unit_price_eur: str


class OrderDetails(Order):
    customer_id: int
    customer_name: str
    lines: list[OrderLine]


class Sales(BaseModel):
    group: str
    orders: int
    items: int
    revenue_eur: str


class SalesReport(BaseModel):
    rows: list[Sales]
    more: bool


class WaitingOrder(BaseModel):
    id: int
    customer_id: int
    created_at: str
    days_waiting: int
    total_eur: str


class WaitingOrders(BaseModel):
    count: int = Field(description="All orders that are waiting, not only the rows shown.")
    rows: list[WaitingOrder]
    more: bool


@mcp.tool(title="Find customers", annotations=READ_ONLY)
def find_customers(
    name: Annotated[str, Field(min_length=2, max_length=80, description="Full name or a part of it.")],
    limit: Limit = 10,
) -> Customers:
    """Find customers by name, to get the customer id that customer_orders needs.

    Different customers can have the same name. If there is more than one match, ask which one is meant.
    """
    # % and _ are wildcards in LIKE. In a name they are just characters.
    pattern = name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    rows, more = database.read(
        "SELECT id, name, country, email FROM customers WHERE name LIKE :p ESCAPE '\\' ORDER BY name, id",
        {"p": f"%{pattern}%"},
        limit,
    )
    return Customers(rows=[Customer(**{**r, "email": _hide(r["email"])}) for r in rows], more=more)


@mcp.tool(title="Orders of one customer", annotations=READ_ONLY)
def customer_orders(customer_id: int, status: Status | None = None, limit: Limit = 20) -> Orders:
    """List one customer's orders, newest first, with the total of each order."""
    found, _ = database.read("SELECT id FROM customers WHERE id = :id", {"id": customer_id}, 1)
    if not found:
        raise ToolError(f"There is no customer {customer_id}. Use find_customers to get the right id.")
    rows, more = database.read(
        """SELECT o.id, o.created_at, o.status, SUM(l.quantity * l.unit_price_cents) AS cents
           FROM orders o JOIN order_lines l ON l.order_id = o.id
           WHERE o.customer_id = :id AND (:status IS NULL OR o.status = :status)
           GROUP BY o.id ORDER BY o.created_at DESC, o.id DESC""",
        {"id": customer_id, "status": status},
        limit,
    )
    return Orders(rows=[Order(total_eur=_euros(r.pop("cents")), **r) for r in rows], more=more)


@mcp.tool(title="One order", annotations=READ_ONLY)
def order_details(order_id: int) -> OrderDetails:
    """One order by its number: customer, status, total and what is in it."""
    lines, _ = database.read(
        """SELECT o.id, o.created_at, o.status, o.customer_id, c.name AS customer_name,
                  p.name AS product, l.quantity, l.unit_price_cents AS cents
           FROM orders o
           JOIN customers c ON c.id = o.customer_id
           JOIN order_lines l ON l.order_id = o.id
           JOIN products p ON p.id = l.product_id
           WHERE o.id = :id ORDER BY l.id""",
        {"id": order_id},
        1000,
    )
    if not lines:
        raise ToolError(f"There is no order {order_id}. customer_orders lists the orders of one customer.")
    return OrderDetails(
        **{k: lines[0][k] for k in ("id", "created_at", "status", "customer_id", "customer_name")},
        total_eur=_euros(sum(r["quantity"] * r["cents"] for r in lines)),
        lines=[OrderLine(product=r["product"], quantity=r["quantity"], unit_price_eur=_euros(r["cents"])) for r in lines],
    )


GROUPS = {
    "month": "substr(o.created_at, 1, 7)",
    "category": "p.category",
    "product": "p.name",
    "country": "c.country",
}


@mcp.tool(title="Sales report", annotations=READ_ONLY)
def sales(
    first_day: date,
    last_day: Annotated[date, Field(description="This day is included.")],
    group_by: Literal["month", "category", "product", "country"],
    limit: Limit = 50,
) -> SalesReport:
    """Orders, items sold and revenue for a period, by month, category, product or country.

    Counts paid and shipped orders. Unpaid and cancelled orders are left out: they are not revenue.
    Months come in calendar order, everything else with the highest revenue first.
    One order can hold products of several categories, so do not add up `orders` over categories or products.
    """
    if last_day < first_day:
        raise ToolError("last_day is before first_day.")
    order = "grp" if group_by == "month" else "cents DESC, grp"
    # group_by can only be one of the four keys above, so no text from outside ever becomes SQL.
    rows, more = database.read(
        f"""SELECT {GROUPS[group_by]} AS grp, COUNT(DISTINCT o.id) AS orders, SUM(l.quantity) AS items,
                   SUM(l.quantity * l.unit_price_cents) AS cents
            FROM orders o
            JOIN order_lines l ON l.order_id = o.id
            JOIN products p ON p.id = l.product_id
            JOIN customers c ON c.id = o.customer_id
            WHERE o.created_at >= :first AND o.created_at < :end AND o.status IN ('paid', 'shipped')
            GROUP BY grp ORDER BY {order}""",
        {"first": first_day.isoformat(), "end": (last_day + timedelta(days=1)).isoformat()},
        limit,
    )
    return SalesReport(
        rows=[Sales(group=r["grp"], orders=r["orders"], items=r["items"], revenue_eur=_euros(r["cents"])) for r in rows],
        more=more,
    )


@mcp.tool(title="Paid orders that were not shipped", annotations=READ_ONLY)
def waiting_orders(
    today: Annotated[date, Field(description="The day to count from.")],
    min_days: Annotated[int, Field(ge=0, le=3650, description="Waiting for at least this many days.")] = 7,
    limit: Limit = 20,
) -> WaitingOrders:
    """Orders that are paid but still not shipped, the longest wait first.

    The wait counts from the day of the order: the shop does not store the day of the payment.
    """
    where = "o.status = 'paid' AND date(o.created_at) <= :latest"
    params = {"latest": (today - timedelta(days=min_days)).isoformat()}
    count = database.read(f"SELECT COUNT(*) AS n FROM orders o WHERE {where}", params, 1)[0][0]["n"]
    rows, more = database.read(
        f"""SELECT o.id, o.customer_id, o.created_at, SUM(l.quantity * l.unit_price_cents) AS cents
            FROM orders o JOIN order_lines l ON l.order_id = o.id
            WHERE {where} GROUP BY o.id ORDER BY o.created_at, o.id""",
        params,
        limit,
    )
    for r in rows:
        r["total_eur"] = _euros(r.pop("cents"))
        r["days_waiting"] = (today - date.fromisoformat(r["created_at"][:10])).days
    return WaitingOrders(count=count, rows=[WaitingOrder(**r) for r in rows], more=more)


def _euros(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def _hide(email: str) -> str:
    return f"{email[0]}***@{email.split('@')[1]}"


if __name__ == "__main__":
    mcp.run()
