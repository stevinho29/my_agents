import pytest
from langgraph.types import Command

from ticket_automation import nodes


def refund_rows(query, order_id):
    return query(
        "SELECT * FROM refund WHERE order_id = ? ORDER BY refund_id", (order_id,)
    )


class TestRefundHappyPath:
    def test_creates_an_approved_refund_for_the_order_amount(self, state_for, query):
        result = nodes.refund(state_for("TCK-005"))

        assert result == {"action": "refund"}
        (row,) = refund_rows(query, "ORD-1005")
        assert row["ticket_id"] == "TCK-005"
        assert row["amount"] == 249.99
        assert row["status"] == "approved"

    def test_marks_order_refunded_and_ticket_resolved(self, state_for, query):
        nodes.refund(state_for("TCK-005"))

        (order,) = query("SELECT status FROM orders WHERE order_id = 'ORD-1005'")
        (ticket,) = query(
            "SELECT status, action FROM ticket WHERE ticket_id = 'TCK-005'"
        )
        assert order["status"] == "refunded"
        assert ticket == {"status": "resolved", "action": "refund"}

    def test_a_rejected_refund_does_not_block_a_new_one(
        self, state_for, query, execute
    ):
        execute("UPDATE refund SET status = 'rejected' WHERE ticket_id = 'TCK-001'")

        result = nodes.refund(state_for("TCK-001"))

        assert result == {"action": "refund"}
        assert [r["status"] for r in refund_rows(query, "ORD-1001")] == [
            "rejected",
            "approved",
        ]


class TestRefundNothingToDo:
    def test_ticket_not_in_database_raises(self, state_for):
        with pytest.raises(ValueError, match="NOPE"):
            nodes.refund(state_for("NOPE"))

    def test_ticket_without_order_changes_nothing(self, state_for, query):
        before = query("SELECT COUNT(*) AS n FROM refund")

        assert nodes.refund(state_for("TCK-007")) == {}

        assert query("SELECT COUNT(*) AS n FROM refund") == before

    def test_order_missing_in_database_changes_nothing(self, state_for, query, execute):
        execute("UPDATE ticket SET order_id = 'ORD-9999' WHERE ticket_id = 'TCK-005'")

        assert nodes.refund(state_for("TCK-005")) == {}
        assert query("SELECT * FROM refund WHERE ticket_id = 'TCK-005'") == []


class TestRefundNeedsHumanConfirmation:
    """Cas où `refund` demande confirmation via `interrupt` (il faut un graphe + checkpointer)."""

    def test_existing_refund_triggers_an_interrupt(
        self, node_graph, state_for, query, config
    ):
        app = node_graph(nodes.refund)

        result = app.invoke(state_for("TCK-001"), config)

        (interrupt,) = result["__interrupt__"]
        assert interrupt.value["ticket_id"] == "TCK-001"
        assert interrupt.value["order_id"] == "ORD-1001"
        assert len(refund_rows(query, "ORD-1001")) == 1  # rien d'écrit avant la réponse

    def test_human_refuses_nothing_is_written(
        self, node_graph, state_for, query, config
    ):
        app = node_graph(nodes.refund)
        app.invoke(state_for("TCK-001"), config)

        app.invoke(Command(resume=False), config)

        assert len(refund_rows(query, "ORD-1001")) == 1
        (order,) = query("SELECT status FROM orders WHERE order_id = 'ORD-1001'")
        assert order["status"] == "delivered"

    def test_human_confirms_refund_is_created(
        self, node_graph, state_for, query, config
    ):
        app = node_graph(nodes.refund)
        app.invoke(state_for("TCK-001"), config)

        app.invoke(Command(resume=True), config)

        rows = refund_rows(query, "ORD-1001")
        assert len(rows) == 2 and rows[-1]["status"] == "approved"
        (order,) = query("SELECT status FROM orders WHERE order_id = 'ORD-1001'")
        assert order["status"] == "refunded"

    def test_ticket_already_resolved_triggers_an_interrupt(
        self, node_graph, state_for, config
    ):
        app = node_graph(nodes.refund)

        result = app.invoke(state_for("TCK-004"), config)  # TCK-004 est 'resolved'

        assert result["__interrupt__"][0].value["ticket_status"] == "resolved"
