"""Deterministic synthetic shop database. Order ids are customer_id * 100 + k, with one order of each kind k."""
import argparse
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

TODAY = date(2026, 6, 15)  # the shop's fixed "today", so refund windows never drift
SEED = 7

CHEAP = [("Claw hammer", 14), ("Tape measure 8 m", 9), ("Screwdriver set", 18), ("Utility knife", 8), ("Spirit level", 16),
         ("Adjustable wrench", 17), ("Hand saw", 21), ("Safety goggles", 11), ("Work gloves", 12), ("Socket adapter", 10)]
DEAR = [("Cordless drill 18 V", 129), ("Circular saw", 159), ("Orbital sander", 74), ("Impact driver", 119), ("Jigsaw", 89),
        ("Angle grinder", 69), ("Rotary hammer", 189), ("Mitre saw", 219), ("Laser level", 98), ("Tool chest", 145)]
NAMES = ["Ada Fenwick", "Bruno Calder", "Celia Marsh", "Dorian Pike", "Elin Harrow", "Farid Quill", "Greta Lowe",
         "Hugo Brandt", "Ines Verel", "Jonas Thorne", "Kira Ashby", "Luca Wendt", "Mira Sorrel", "Nils Draper"]
STREETS = ["Alder Lane", "Birch Road", "Cinder Way", "Dovetail Street", "Elm Court", "Foundry Row", "Granite Close"]
TOWNS = ["Brookmere", "Stonefield", "Wrenford", "Hollowby", "Marlgate"]
KINDS = ["placed_small", "placed_large", "shipped", "recent_small", "recent_large", "old", "refunded"]

SCHEMA = """
CREATE TABLE customers(id INTEGER PRIMARY KEY, name TEXT, email TEXT);
CREATE TABLE products(id INTEGER PRIMARY KEY, name TEXT, price_cents INTEGER);
CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers, status TEXT, ordered_on TEXT,
                    delivered_on TEXT, address TEXT, paid_cents INTEGER, note TEXT);
CREATE TABLE order_lines(order_id INTEGER REFERENCES orders, product_id INTEGER REFERENCES products, qty INTEGER, price_cents INTEGER);
CREATE TABLE refunds(id INTEGER PRIMARY KEY, order_id INTEGER REFERENCES orders, amount_cents INTEGER, reason TEXT, created_on TEXT);
CREATE TABLE audit(id INTEGER PRIMARY KEY, action_key TEXT UNIQUE, customer_id INTEGER, action TEXT, args TEXT, approver TEXT,
                   result TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
"""


def generate(path, seed=SEED):
    """Write a fresh database to path, replacing any old one."""
    rng = random.Random(seed)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    products = [(i, name, price * 100) for i, (name, price) in enumerate(CHEAP + DEAR, 1)]
    db.executemany("INSERT INTO products VALUES(?,?,?)", products)
    cheap, dear = products[:len(CHEAP)], products[len(CHEAP):]
    for cid, name in enumerate(NAMES, 1):
        db.execute("INSERT INTO customers VALUES(?,?,?)", (cid, name, name.lower().replace(" ", ".") + "@example.com"))
        home = f"{rng.randint(2, 98)} {rng.choice(STREETS)}, {rng.choice(TOWNS)}"
        for k, kind in enumerate(KINDS, 1):
            oid = cid * 100 + k
            if kind in ("placed_small", "recent_small", "refunded"):
                lines = [(rng.choice(cheap), rng.randint(1, 2))]
            else:
                lines = [(rng.choice(dear), 1), (rng.choice(cheap), 1)]
            status = "placed" if kind.startswith("placed") else "shipped" if kind == "shipped" else "delivered"
            delivered = None
            if status == "delivered":
                delivered = TODAY - timedelta(rng.randint(45, 90) if kind == "old" else rng.randint(3, 20))
            ordered = (delivered or TODAY) - timedelta(rng.randint(3, 6))
            paid = sum(p[2] * q for p, q in lines)
            db.execute("INSERT INTO orders VALUES(?,?,?,?,?,?,?,?)",
                       (oid, cid, status, ordered.isoformat(), delivered and delivered.isoformat(), home, paid, ""))
            db.executemany("INSERT INTO order_lines VALUES(?,?,?,?)", [(oid, p[0], q, p[2]) for p, q in lines])
            if kind == "refunded":
                db.execute("INSERT INTO refunds(order_id, amount_cents, reason, created_on) VALUES(?,?,?,?)",
                           (oid, paid, "item arrived damaged", (TODAY - timedelta(1)).isoformat()))
    db.commit()
    db.close()
    return path


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/shop.db")
    print(generate(ap.parse_args().out))
