import os

import pytest
from langchain_core.messages import AIMessage, SystemMessage

# Le modèle est créé à l'import de watcher.nodes : une clé factice évite
# toute dépendance à une vraie clé pendant les tests.
os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")

from watcher import nodes


class FakeModel:
    """Remplace le LLM : répond selon le prompt système reçu et enregistre les appels."""

    def __init__(self, splitter_output="Q1 // Q2 // Q3"):
        self.splitter_output = splitter_output
        self.calls = []

    def invoke(self, messages):
        self.calls.append(messages)
        system = next(m.content for m in messages if isinstance(m, SystemMessage))
        user = messages[-1].content
        if system == nodes.SPLITTER_SYSTEM_PROMPT:
            return AIMessage(content=self.splitter_output)
        if system == nodes.WORKER_SYSTEM_PROMPT:
            return AIMessage(content=f"Réponse à : {user.strip()}")
        if system == nodes.SYNTHETIZER_SYSTEM_PROMPT:
            return AIMessage(content="RAPPORT FINAL")
        raise AssertionError(f"Prompt système inattendu : {system!r}")


@pytest.fixture
def fake_model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(nodes, "model", fake)
    return fake
