import json

import pytest
from langchain_core.messages import HumanMessage, SystemMessage

from ticket_automation import nodes


def sent_context(fake_chat_model):
    (messages,) = fake_chat_model.calls
    human = next(m for m in messages if isinstance(m, HumanMessage))
    return json.loads(human.content)


class TestInformationRetriever:
    def test_returns_the_model_answer(self, fake_chat_model, state_for):
        fake_chat_model.answer = "Votre colis arrive demain."

        result = nodes.information_retriever(state_for("TCK-002"))

        assert result == {"answer": "Votre colis arrive demain."}

    def test_context_contains_ticket_and_order(self, fake_chat_model, state_for):
        nodes.information_retriever(state_for("TCK-002"))

        context = sent_context(fake_chat_model)
        assert context["ticket"]["ticket_id"] == "TCK-002"
        assert context["order"]["order_id"] == "ORD-1002"
        assert context["order"]["status"] == "shipped"
        assert context["refund"] is None

    def test_context_contains_existing_refund(self, fake_chat_model, state_for):
        nodes.information_retriever(state_for("TCK-001"))

        context = sent_context(fake_chat_model)
        assert context["refund"]["status"] == "pending"

    def test_ticket_without_order_still_gets_an_answer(
        self, fake_chat_model, state_for
    ):
        result = nodes.information_retriever(state_for("TCK-007"))

        assert result["answer"]
        context = sent_context(fake_chat_model)
        assert context["order"] is None and context["refund"] is None

    def test_uses_its_own_prompt_and_the_policy(self, fake_chat_model, state_for):
        nodes.information_retriever(state_for("TCK-004"))

        (messages,) = fake_chat_model.calls
        policy = (nodes.BASE_DIR / "politique_ecommerce.md").read_text(encoding="utf-8")
        assert isinstance(messages[0], SystemMessage)
        assert messages[0].content == nodes.INFORMATION_RETRIEVER_SYSTEM_PROMPT
        assert policy in messages[1].content

    def test_unknown_ticket_raises(self, fake_chat_model, state_for):
        with pytest.raises(ValueError, match="NOPE"):
            nodes.information_retriever(state_for("NOPE"))
        assert fake_chat_model.calls == []
