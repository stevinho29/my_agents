import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "ticket_automation.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    order_id     TEXT PRIMARY KEY,
    customer_email  TEXT NOT NULL,
    amount         REAL NOT NULL,
    status          TEXT NOT NULL DEFAULT 'paid'
                    CHECK (status IN ('paid', 'shipped', 'delivered', 'cancelled', 'refunded')),
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    delivered_at    TEXT
);

CREATE TABLE IF NOT EXISTS ticket (
    ticket_id       TEXT PRIMARY KEY,
    order_id     TEXT REFERENCES orders(order_id),
    customer_email  TEXT NOT NULL,
    subject         TEXT NOT NULL,
    body            TEXT NOT NULL,
    intent          TEXT CHECK (intent IN ('refund', 'information')),
    action          TEXT CHECK (action IN ('refund', 'human_review', 'auto')),
    status          TEXT NOT NULL DEFAULT 'open'
                    CHECK (status IN ('open', 'in_review', 'resolved')),
    received_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS refund (
    refund_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id       TEXT NOT NULL REFERENCES ticket(ticket_id),
    order_id     TEXT NOT NULL REFERENCES orders(order_id),
    amount         REAL NOT NULL,
    reason           TEXT,
    status          TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'approved', 'rejected', 'paid')),
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_ticket_email ON ticket(customer_email);
CREATE INDEX IF NOT EXISTS idx_orders_email ON orders(customer_email);
CREATE INDEX IF NOT EXISTS idx_refund_order ON refund(order_id);
"""


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with get_connection() as conn:
        conn.executescript(SCHEMA)


if __name__ == "__main__":
    init_db()
    print(f"Database created : {DB_PATH}")
