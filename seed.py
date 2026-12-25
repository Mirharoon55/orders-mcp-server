"""Creates shop.db: a made-up shop with 2,000 customers and 20,000 orders. The same data every time."""

import random
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

SCHEMA = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL, country TEXT NOT NULL);
CREATE TABLE products  (id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL,
                        price_cents INTEGER NOT NULL, stock INTEGER NOT NULL);
CREATE TABLE orders    (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id),
                        status TEXT NOT NULL CHECK (status IN ('unpaid', 'paid', 'shipped', 'cancelled')),
                        created_at TEXT NOT NULL);
CREATE TABLE order_lines (id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id),
                        product_id INTEGER NOT NULL REFERENCES products(id),
                        quantity INTEGER NOT NULL, unit_price_cents INTEGER NOT NULL);
CREATE INDEX ix_orders_customer ON orders (customer_id, created_at);
CREATE INDEX ix_orders_created ON orders (created_at);
CREATE INDEX ix_order_lines_order ON order_lines (order_id);
"""
FIRST = "Anna Ben Carla David Elif Farid Grace Hugo Ines Jonas Katya Liam Mina Noor Oscar Priya Ravi Sofia Tomas Yuki".split()
LAST = "Adler Brandt Costa Dubois Eriksen Fischer Garcia Hansen Ivanov Jensen Kowalski Lopez Moreau Novak Olsen Petrov Rossi Silva Tanaka Weber".split()
COUNTRIES = "Germany France Spain Italy Norway Poland Portugal Japan".split()
CATEGORIES = {
    "Kitchen": "Kettle Toaster Blender Pan Knife Scale".split(),
    "Garden": "Spade Rake Hose Lantern Planter Gloves".split(),
    "Office": "Lamp Chair Desk Notebook Stapler Monitor".split(),
    "Sport": "Racket Helmet Mat Bottle Rope Dumbbell".split(),
}
START, END = datetime(2025, 1, 1), datetime(2026, 12, 1)


def create(path: Path) -> None:
    path.unlink(missing_ok=True)
    rng = random.Random(7)
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)

    customers = []
    for i in range(1, 2001):
        first, last = rng.choice(FIRST), rng.choice(LAST)
        customers.append((i, f"{first} {last}", f"{first}.{last}{i}@example.com".lower(), rng.choice(COUNTRIES)))
    db.executemany("INSERT INTO customers VALUES (?, ?, ?, ?)", customers)

    products = []
    for category, names in CATEGORIES.items():
        for name in names:
            products.append((len(products) + 1, name, category, rng.randint(500, 25_000), rng.randint(0, 120)))
    db.executemany("INSERT INTO products VALUES (?, ?, ?, ?, ?)", products)

    minutes = int((END - START).total_seconds() // 60)
    orders, lines = [], []
    for order_id, minute in enumerate(sorted(rng.randrange(minutes) for _ in range(20_000)), start=1):
        created = START + timedelta(minutes=minute)
        old = (END - created).days > 10
        # Most old orders are shipped. A few were paid and then forgotten.
        weights = (2, 1, 90, 7) if old else (20, 50, 25, 5)
        status = rng.choices(("unpaid", "paid", "shipped", "cancelled"), weights)[0]
        orders.append((order_id, rng.randint(1, 2000), status, created.isoformat(sep=" ")))
        for product in rng.sample(products, rng.randint(1, 4)):
            lines.append((len(lines) + 1, order_id, product[0], rng.randint(1, 3), product[3]))
    db.executemany("INSERT INTO orders VALUES (?, ?, ?, ?)", orders)
    db.executemany("INSERT INTO order_lines VALUES (?, ?, ?, ?, ?)", lines)
    db.commit()
    db.close()


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name("shop.db"))
    create(target)
    print(f"{target} is ready", file=sys.stderr)
