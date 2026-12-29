from ticket_automation.db import get_connection, init_db

# (order_id, customer_email, amount, status, created_at, delivered_at)
ORDERS = [
    (
        "ORD-1001",
        "alice.martin@example.com",
        59.90,
        "delivered",
        "2026-11-20 10:15:00",
        "2026-11-25 14:30:00",
    ),
    (
        "ORD-1002",
        "alice.martin@example.com",
        24.50,
        "shipped",
        "2026-12-08 09:00:00",
        None,
    ),
    (
        "ORD-1003",
        "bob.durand@example.com",
        129.00,
        "delivered",
        "2026-10-02 18:42:00",
        "2026-10-07 11:05:00",
    ),
    (
        "ORD-1004",
        "chloe.bernard@example.com",
        15.90,
        "paid",
        "2026-12-11 20:10:00",
        None,
    ),
    (
        "ORD-1005",
        "david.petit@example.com",
        249.99,
        "delivered",
        "2026-12-01 13:20:00",
        "2026-12-04 16:45:00",
    ),
    (
        "ORD-1006",
        "emma.leroy@example.com",
        74.00,
        "cancelled",
        "2026-12-05 08:30:00",
        None,
    ),
    (
        "ORD-1007",
        "bob.durand@example.com",
        39.90,
        "refunded",
        "2026-11-10 15:00:00",
        "2026-11-14 10:00:00",
    ),
]

# (ticket_id, order_id, customer_email, subject, body, intent, action, status, received_at)
TICKETS = [
    (
        "TCK-001",
        "ORD-1001",
        "alice.martin@example.com",
        "Refund for my order",
        "Hello, the product I received doesn't suit me. I would like a refund for order ORD-1001.",
        "refund",
        "refund",
        "open",
        "2026-12-09T09:12:00",
    ),
    (
        "TCK-002",
        "ORD-1002",
        "alice.martin@example.com",
        "Where is my package?",
        "Hello, my order ORD-1002 shipped 4 days ago, when will it be delivered?",
        "information",
        "auto",
        "open",
        "2026-12-12T08:30:00",
    ),
    (
        "TCK-003",
        "ORD-1003",
        "bob.durand@example.com",
        "Late return",
        "I would like to send back the item from order ORD-1003 and get a refund, is that possible?",
        "refund",
        "human_review",
        "in_review",
        "2026-12-10T14:05:00",
    ),
    (
        "TCK-004",
        "ORD-1004",
        "chloe.bernard@example.com",
        "Delivery times",
        "What are your delivery times for pickup points?",
        "information",
        "auto",
        "resolved",
        "2026-12-12T07:45:00",
    ),
    (
        "TCK-005",
        "ORD-1005",
        "david.petit@example.com",
        "Defective product",
        "The item from order ORD-1005 doesn't work at all, I am requesting a refund. Photos attached.",
        "refund",
        "human_review",
        "open",
        "2026-12-11T17:20:00",
    ),
    (
        "TCK-006",
        "ORD-1006",
        "emma.leroy@example.com",
        "Cancelled order, refund?",
        "I cancelled ORD-1006 but I haven't seen the refund on my account.",
        "refund",
        "refund",
        "open",
        "2026-12-12T09:10:00",
    ),
    (
        "TCK-007",
        None,
        "frank.moreau@example.com",
        "Return policy",
        "How long do I have to return an item?",
        "information",
        "auto",
        "open",
        "2026-12-12T09:25:00",
    ),
]

# (ticket_id, order_id, amount, reason, status, created_at)
REFUNDS = [
    (
        "TCK-006",
        "ORD-1006",
        74.00,
        "Order cancelled before shipping",
        "approved",
        "2026-12-12 09:30:00",
    ),
    (
        "TCK-001",
        "ORD-1001",
        59.90,
        "Product doesn't suit the customer (return within 30 days)",
        "pending",
        "2026-12-09 09:20:00",
    ),
]


def seed() -> None:
    init_db()
    with get_connection() as conn:
        # Tables are cleared on each run so the seed stays idempotent
        conn.execute("DELETE FROM refund")
        conn.execute("DELETE FROM ticket")
        conn.execute("DELETE FROM orders")
        conn.execute("DELETE FROM sqlite_sequence WHERE name = 'refund'")
        conn.executemany(
            "INSERT INTO orders (order_id, customer_email, amount, status, created_at, delivered_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ORDERS,
        )
        conn.executemany(
            "INSERT INTO ticket (ticket_id, order_id, customer_email, subject, body, intent, action, status, received_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            TICKETS,
        )
        conn.executemany(
            "INSERT INTO refund (ticket_id, order_id, amount, reason, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            REFUNDS,
        )
    print(
        f"Inserted {len(ORDERS)} orders, {len(TICKETS)} tickets, {len(REFUNDS)} refunds."
    )


if __name__ == "__main__":
    seed()
