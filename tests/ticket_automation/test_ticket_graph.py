import pytest
from langgraph.types import Command


@pytest.fixture
def app():
    # Importé ici : agent.py appelle seed() à l'import, la base de test est déjà active (fixture autouse).
    from ticket_automation.agent import agent

    return agent()


def classify_as(fake_classifier, intent, urgency="not_urgent", tone="calm"):
    fake_classifier.output = {"intent": intent, "urgency": urgency, "tone": tone}


class TestInformationFlow:
    def test_question_is_answered_and_nothing_is_refunded(
        self, app, fake_classifier, fake_chat_model, state_for, config, query
    ):
        classify_as(fake_classifier, "information")
        fake_chat_model.answer = "Livraison en point relais : 3 à 5 jours ouvrés."

        result = app.invoke(state_for("TCK-004"), config)

        assert result["intent"] == "information"
        assert result["answer"] == "Livraison en point relais : 3 à 5 jours ouvrés."
        assert query("SELECT COUNT(*) AS n FROM refund") == [{"n": 2}]


class TestRefundFlow:
    def test_policy_approves_refund_is_created(
        self, app, fake_classifier, fake_refund_model, state_for, config, query
    ):
        classify_as(fake_classifier, "refund", urgency="urgent", tone="irritated")
        fake_refund_model.output = {"action": "refund"}

        result = app.invoke(state_for("TCK-005"), config)

        assert (result["intent"], result["urgency"], result["tone"]) == (
            "refund",
            "urgent",
            "irritated",
        )
        (row,) = query("SELECT * FROM refund WHERE ticket_id = 'TCK-005'")
        assert row["status"] == "approved"
        (ticket,) = query("SELECT status FROM ticket WHERE ticket_id = 'TCK-005'")
        assert ticket["status"] == "resolved"

    def test_unclear_case_waits_for_human_then_refunds(
        self, app, fake_classifier, fake_refund_model, state_for, config, query
    ):
        classify_as(fake_classifier, "refund")
        fake_refund_model.output = {"action": "human_review"}

        paused = app.invoke(state_for("TCK-005"), config)
        assert "__interrupt__" in paused
        assert query("SELECT * FROM refund WHERE ticket_id = 'TCK-005'") == []

        app.invoke(Command(resume=True), config)

        (row,) = query("SELECT * FROM refund WHERE ticket_id = 'TCK-005'")
        assert row["status"] == "approved"

    def test_unclear_case_rejected_by_human_creates_no_refund(
        self, app, fake_classifier, fake_refund_model, state_for, config, query
    ):
        classify_as(fake_classifier, "refund")
        fake_refund_model.output = {"action": "human_review"}
        app.invoke(state_for("TCK-005"), config)

        app.invoke(Command(resume=False), config)

        assert query("SELECT * FROM refund WHERE ticket_id = 'TCK-005'") == []
        (order,) = query("SELECT status FROM orders WHERE order_id = 'ORD-1005'")
        assert order["status"] == "delivered"
