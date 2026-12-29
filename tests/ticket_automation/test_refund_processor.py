from langgraph.types import Command

from ticket_automation import nodes


class TestRefundProcessorAutomaticDecision:
    def test_policy_says_refund_goes_straight_to_refund(
        self, fake_refund_model, state_for
    ):
        fake_refund_model.output = {"action": "refund"}

        result = nodes.refund_processor(state_for("TCK-005"))

        assert result == {"action": "refund"}

    def test_model_receives_the_policy_text_and_the_ticket(
        self, fake_refund_model, state_for
    ):
        nodes.refund_processor(state_for("TCK-005"))

        (messages,) = fake_refund_model.calls
        policy = (nodes.BASE_DIR / "politique_ecommerce.md").read_text(encoding="utf-8")
        assert messages[0].content == nodes.REFUND_PROCESSOR_SYSTEM_PROMPT
        assert policy in messages[1].content
        assert "TCK-005" in messages[-1].content


class TestRefundProcessorHumanDecision:
    """Quand la politique ne suffit pas, le graphe se met en pause et attend un humain."""

    def test_graph_pauses_with_the_ticket_in_the_payload(
        self, fake_refund_model, node_graph, state_for, config
    ):
        fake_refund_model.output = {"action": "human_review"}
        app = node_graph(nodes.refund_processor)

        result = app.invoke(state_for("TCK-003"), config)

        (interrupt,) = result["__interrupt__"]
        assert interrupt.value["ticket"]["ticket_id"] == "TCK-003"

    def test_human_approves(self, fake_refund_model, node_graph, state_for, config):
        fake_refund_model.output = {"action": "human_review"}
        app = node_graph(nodes.refund_processor)
        app.invoke(state_for("TCK-003"), config)

        result = app.invoke(Command(resume=True), config)

        assert result["action"] == "refund"

    def test_human_rejects_ends_without_refund_action(
        self, fake_refund_model, node_graph, state_for, config
    ):
        fake_refund_model.output = {"action": "human_review"}
        app = node_graph(nodes.refund_processor)
        app.invoke(state_for("TCK-003"), config)

        result = app.invoke(Command(resume=False), config)

        assert "action" not in result
        assert "__interrupt__" not in result
