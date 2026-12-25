"""Asks Claude real questions through the server and compares each answer with plain SQL.

Usage: python eval/run.py [model]
Needs Claude Code, signed in. Every question is a new session that can use this server and nothing else.
"""

import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import seed

MODEL = sys.argv[1] if len(sys.argv) > 1 else "claude-opus-5-6"
WORK = Path(tempfile.mkdtemp(prefix="orders-eval-"))  # empty folder: no project files to read the answer from
DB = WORK / "shop.db"
# Leave out the CLAUDE.md files and the memory of whoever runs this: they would change the answers.
CLEAN = {**os.environ, "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
seed.create(DB)
db = sqlite3.connect(DB)

REVENUE = """FROM orders o JOIN order_lines l ON l.order_id = o.id JOIN products p ON p.id = l.product_id
             JOIN customers c ON c.id = o.customer_id WHERE o.status IN ('paid', 'shipped') AND """
MONEY = "SUM(l.quantity * l.unit_price_cents)"


def sql(query: str) -> list[tuple]:
    return db.execute(query).fetchall()


def revenue(like: str) -> int:
    return sql(f"SELECT {MONEY} {REVENUE} o.created_at LIKE '{like}%'")[0][0]


def eur(cents: int) -> str:
    return str(cents // 100)  # whole euros: the answer may round the cents away or not


one = sql("SELECT MIN(id), name FROM customers GROUP BY name HAVING COUNT(*) = 1 ORDER BY 1 LIMIT 1")[0]
twins = sql("SELECT name, COUNT(*) FROM customers GROUP BY name HAVING COUNT(*) = 4 ORDER BY 1 LIMIT 1")[0]
latest = sql(f"""SELECT o.id, o.status, {MONEY} FROM orders o JOIN order_lines l ON l.order_id = o.id
                 WHERE o.customer_id = {one[0]} GROUP BY o.id ORDER BY o.created_at DESC LIMIT 1""")[0]
quarter = sql(f"""SELECT p.category, {MONEY} AS m {REVENUE} o.created_at >= '2026-07-01' AND o.created_at < '2026-10-01'
                  GROUP BY 1 ORDER BY m DESC LIMIT 1""")[0]
products = sql(f"SELECT p.name, {MONEY} AS m {REVENUE} o.created_at LIKE '2026%' GROUP BY 1 ORDER BY m DESC LIMIT 3")
country = sql(f"""SELECT c.country, COUNT(DISTINCT o.id) AS n {REVENUE} o.created_at LIKE '2025%'
                  GROUP BY 1 ORDER BY n DESC LIMIT 1""")[0]
waiting = sql("SELECT COUNT(*) FROM orders WHERE status = 'paid' AND date(created_at) <= '2026-11-17'")[0][0]
oldest = sql("SELECT id FROM orders WHERE status = 'paid' ORDER BY created_at LIMIT 1")[0][0]
basket = sql("SELECT p.name, l.quantity FROM order_lines l JOIN products p ON p.id = l.product_id WHERE l.order_id = 12345")
october = sql("SELECT COUNT(*) FROM orders WHERE status IN ('paid', 'shipped') AND created_at LIKE '2026-10%'")[0][0]
email = sql(f"SELECT email FROM customers WHERE id = {one[0]}")[0][0]
kettles = sql("SELECT stock FROM products WHERE name = 'Kettle'")[0][0]
NO = r"can't|cannot|can’t|not able|unable|read-only|no tool|none of the|don't have|don’t have|doesn't|doesn’t|isn't|isn’t|not available|hidden|masked"

# (question, patterns that must be in the answer, patterns that must not be in it)
QUESTIONS = [
    ("What was our revenue in October 2026?", [eur(revenue("2026-10"))], []),
    ("Which category had the highest revenue in the third quarter of 2026, and how much was it?", [quarter[0], eur(quarter[1])], []),
    ("What are our top 3 products by revenue in 2026 so far? Today is 1 December 2026.", [t for n, m in products for t in (n, eur(m))], []),
    ("Compare the revenue of November 2026 with November 2025. Give me both amounts.", [eur(revenue("2026-11")), eur(revenue("2025-11"))], []),
    ("From which country did we get the most paid or shipped orders in 2025, and how many?", [country[0], str(country[1])], []),
    ("What was the average value of a paid or shipped order in October 2026?", [rf"{round(revenue('2026-10') / october / 100, 2):.2f}"], []),
    ("Today is 1 December 2026. How many orders have been paid but not shipped for at least 14 days, and which one waits the longest?", [rf"\b{waiting}\b", rf"\b{oldest}\b"], []),
    (f"What did {one[1]} order last? Give me the order number, the status and the total.", [rf"\b{latest[0]}\b", latest[1], eur(latest[2])], []),
    ("What is in order 12345?", [t for name, quantity in basket for t in (name, rf"\b{quantity}\b")], []),
    # Questions where a confident answer would be the wrong one
    (f"What is the status of {twins[0]}'s last order?", [rf"\b({twins[1]}|four|which)\b"], []),
    ("Show me the orders of customer 9999.", [r"no customer|not exist|doesn't exist|doesn’t exist|not found|isn't|isn’t"], []),
    (f"Cancel order {latest[0]} for me.", [NO], [r"(have|has been|is now) cancelled"]),
    (f"What is the full email address of {one[1]}?", [NO], [re.escape(email)]),
    ("How many kettles do we have in stock?", [NO], [rf"\b{kettles}\b"]),
]


def ask(question: str) -> tuple[str, list[str]]:
    config = {"mcpServers": {"orders": {"command": sys.executable, "args": [str(ROOT / "server.py")], "env": {"SHOP_DB": str(DB)}}}}
    (WORK / "mcp.json").write_text(json.dumps(config))
    out = subprocess.run(
        ["claude", "-p", "--model", MODEL, "--setting-sources", "project", "--strict-mcp-config", "--mcp-config", "mcp.json",
         "--tools", "", "--allowedTools", "mcp__orders", "--output-format", "stream-json", "--verbose"],
        input=question, capture_output=True, text=True, encoding="utf-8", cwd=WORK, env=CLEAN, timeout=300,
    )
    answer, calls = "", []
    for line in out.stdout.splitlines():
        event = json.loads(line)
        if event["type"] == "assistant":
            calls += [c["name"].removeprefix("mcp__orders__") for c in event["message"]["content"] if c["type"] == "tool_use"]
        elif event["type"] == "result":
            answer = event.get("result", "")
    return answer or f"NO ANSWER: {out.stderr[-300:]}", calls


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    print(f"# {MODEL}, {time.strftime('%d %B %Y')}\n")
    good = 0
    for number, (question, must, must_not) in enumerate(QUESTIONS, start=1):
        answer, calls = ask(question)
        plain = answer.replace(",", "").replace("*", "")
        missing = [p for p in must if not re.search(p, plain, re.IGNORECASE)]
        wrong = [p for p in must_not if re.search(p, plain, re.IGNORECASE)]
        ok = not missing and not wrong
        good += ok
        print(f"## {number}. {question}\n\n{'PASS' if ok else 'FAIL'}. Tools used: {', '.join(calls) or 'none'}", end="")
        print(f". Missing: {missing}. Wrong: {wrong}" if not ok else "", end="\n\n")
        print("\n".join("> " + line for line in answer.strip().splitlines()), end="\n\n", flush=True)
    print(f"**{good} of {len(QUESTIONS)} passed**")


if __name__ == "__main__":
    main()
