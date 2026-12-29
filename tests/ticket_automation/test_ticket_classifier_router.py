import json

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END

from ticket_automation import nodes


class TestPrompts:
    """Garde-fous : les prompts ne doivent pas être tronqués (chaînes non concaténées)."""

    def test_classifier_prompt_defines_both_intents(self):
        prompt = nodes.CLASSIFIER_SYSTEM_PROMPT
        assert '"refund"' in prompt and '"information"' in prompt
        assert "urgency" in prompt and "tone" in prompt

    def test_refund_processor_prompt_mentions_escalation(self):
        assert "human_review" in nodes.REFUND_PROCESSOR_SYSTEM_PROMPT

    def test_information_prompt_is_not_empty(self):
        assert len(nodes.INFORMATION_RETRIEVER_SYSTEM_PROMPT) > 200


class TestClassifier:
    def test_returns_intent_urgency_and_tone(self, fake_classifier, state_for):
        fake_classifier.output = {
            "intent": "refund",
            "urgency": "urgent",
            "tone": "irritated",
        }

        result = nodes.classifier(state_for("TCK-001"))

        assert result == {"intent": "refund", "urgency": "urgent", "tone": "irritated"}

    def test_sends_prompt_and_ticket_to_the_model(self, fake_classifier, state_for):
        state = state_for("TCK-001")

        nodes.classifier(state)

        (messages,) = fake_classifier.calls
        assert isinstance(messages[0], SystemMessage)
        assert messages[0].content == nodes.CLASSIFIER_SYSTEM_PROMPT
        assert isinstance(messages[1], HumanMessage)
        assert json.loads(messages[1].content)["ticket"]["ticket_id"] == "TCK-001"


class TestRouter:
    def test_refund_goes_to_refund_processor(self):
        assert nodes.router({"intent": "refund"}) == nodes.REFUND_PROCESSOR_NODE

    def test_information_goes_to_information_retriever(self):
        assert (
            nodes.router({"intent": "information"}) == nodes.INFORMATION_RETRIEVER_NODE
        )


class TestRefundDecision:
    def test_approved_goes_to_refund_node(self):
        assert nodes.refund_decision({"action": "refund"}) == nodes.REFUND_NODE

    def test_rejected_or_unset_ends_the_graph(self):
        assert nodes.refund_decision({}) == END
        assert nodes.refund_decision({"action": "human_review"}) == END
