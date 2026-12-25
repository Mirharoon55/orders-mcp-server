import sqlite3

import pytest
from mcp import Client

import database
import seed
from server import mcp

YEAR = {"first_day": "2026-01-01", "last_day": "2026-11-30"}


@pytest.fixture(scope="session")
def shop(tmp_path_factory):
    path = tmp_path_factory.mktemp("db") / "shop.db"
    seed.create(path)
    return path


@pytest.fixture(autouse=True)
def use_shop(shop, monkeypatch):
    monkeypatch.setenv("SHOP_DB", str(shop))


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    async with Client(mcp, raise_exceptions=True) as c:
        yield c


def sql(shop, query, *params):
    """The expected values come from separate, plain SQL, not from the code under test."""
    db = sqlite3.connect(shop)
    try:
        return db.execute(query, params).fetchall()
    finally:
        db.close()


async def call(client, tool, **arguments):
    result = await client.call_tool(tool, arguments)
    assert not result.is_error, result.content
    return result.structured_content


async def error(client, tool, **arguments):
    result = await client.call_tool(tool, arguments)
    assert result.is_error
    return result.content[0].text


@pytest.mark.anyio
async def test_every_tool_says_it_only_reads(client):
    tools = (await client.list_tools()).tools
    assert {t.name for t in tools} == {"find_customers", "customer_orders", "order_details", "sales", "waiting_orders"}
    assert all(t.annotations.read_only_hint and t.description for t in tools)


def test_the_database_refuses_to_write():
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        database.read("DELETE FROM orders WHERE id > 0 RETURNING id --", {}, 1)


@pytest.mark.anyio
async def test_sales_match_plain_sql_and_leave_out_unpaid_and_cancelled(client, shop):
    report = await call(client, "sales", group_by="month", **YEAR)
    cents = sum(round(float(r["revenue_eur"]) * 100) for r in report["rows"])
    query = """SELECT SUM(quantity * unit_price_cents) FROM order_lines WHERE order_id IN
               (SELECT id FROM orders WHERE created_at >= '2026-01-01' AND created_at < '2026-12-01' {})"""
    assert cents == sql(shop, query.format("AND status IN ('paid', 'shipped')"))[0][0]
    assert cents < sql(shop, query.format(""))[0][0]


@pytest.mark.anyio
async def test_the_last_day_is_included(client, shop):
    report = await call(client, "sales", first_day="2026-03-31", last_day="2026-03-31", group_by="month")
    expected = sql(
        shop, "SELECT COUNT(*) FROM orders WHERE date(created_at) = '2026-03-31' AND status IN ('paid', 'shipped')"
    )
    assert report["rows"][0]["orders"] == expected[0][0] > 0


@pytest.mark.anyio
@pytest.mark.parametrize("group_by", ["category", "product", "country"])
async def test_every_grouping_gives_the_same_total(client, group_by):
    def total(report):
        return sum(round(float(r["revenue_eur"]) * 100) for r in report["rows"])

    by_month = await call(client, "sales", group_by="month", **YEAR)
    assert total(await call(client, "sales", group_by=group_by, **YEAR)) == total(by_month)


@pytest.mark.anyio
async def test_a_cut_list_says_so(client):
    assert (await call(client, "sales", group_by="product", limit=3, **YEAR))["more"] is True
    assert (await call(client, "sales", group_by="product", limit=24, **YEAR))["more"] is False


@pytest.mark.anyio
async def test_emails_are_hidden(client):
    result = await client.call_tool("find_customers", {"name": "Anna"})
    assert "***@example.com" in result.content[0].text
    assert "anna." not in result.content[0].text


@pytest.mark.anyio
async def test_wildcards_in_a_name_are_plain_text(client):
    assert (await call(client, "find_customers", name="%%"))["rows"] == []
    assert (await call(client, "find_customers", name="' OR 1=1 --"))["rows"] == []


@pytest.mark.anyio
async def test_customer_orders(client, shop):
    orders = await call(client, "customer_orders", customer_id=42, status="shipped", limit=100)
    expected = sql(shop, "SELECT id FROM orders WHERE customer_id = 42 AND status = 'shipped' ORDER BY created_at DESC")
    assert [o["id"] for o in orders["rows"]] == [r[0] for r in expected]


@pytest.mark.anyio
async def test_order_details(client, shop):
    order = await call(client, "order_details", order_id=18249)
    cents, lines = sql(shop, "SELECT SUM(quantity * unit_price_cents), COUNT(*) FROM order_lines WHERE order_id = 18249")[0]
    assert order["total_eur"] == f"{cents / 100:.2f}"
    assert len(order["lines"]) == lines
    assert "no order 99999" in await error(client, "order_details", order_id=99999)


@pytest.mark.anyio
async def test_waiting_orders(client, shop):
    result = await call(client, "waiting_orders", today="2026-12-01", min_days=30, limit=5)
    expected = sql(shop, "SELECT COUNT(*) FROM orders WHERE status = 'paid' AND created_at < '2026-11-02'")
    assert result["count"] == expected[0][0] > 5
    assert result["more"] is True and all(r["days_waiting"] >= 30 for r in result["rows"])


@pytest.mark.anyio
async def test_errors_tell_the_model_what_to_do_next(client):
    assert "find_customers" in await error(client, "customer_orders", customer_id=999_999)
    assert "before" in await error(client, "sales", first_day="2026-02-01", last_day="2026-01-01", group_by="month")
    assert "100" in await error(client, "find_customers", name="Anna", limit=5000)


@pytest.mark.anyio
async def test_a_slow_query_is_stopped(client, monkeypatch):
    monkeypatch.setattr(database, "TIME_LIMIT", 0.0)
    assert "shorter period" in await error(client, "sales", group_by="product", **YEAR)


@pytest.mark.anyio
async def test_a_missing_database_is_explained(client, monkeypatch, tmp_path):
    monkeypatch.setenv("SHOP_DB", str(tmp_path / "none.db"))
    assert "seed.py" in await error(client, "find_customers", name="Anna")
