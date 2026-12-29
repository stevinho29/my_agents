import os
import sqlite3

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

# Le modèle est créé à l'import de ticket_automation.nodes : une clé factice évite
# toute dépendance à une vraie clé pendant les tests.
os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")

from ticket_automation import db, nodes
from ticket_automation.seed import seed
from ticket_automation.state import OverallState


@pytest.fixture(autouse=True)
def test_db(tmp_path, monkeypatch):
    """Base SQLite temporaire, remplie avec le seed : la vraie base n'est jamais touchée."""
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    seed()
    return db.DB_PATH


@pytest.fixture
def query(test_db):
    """Exécute un SELECT sur la base de test et renvoie une liste de dicts."""

    def _query(sql, params=()):
        conn = sqlite3.connect(test_db)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, params)]
        finally:
            conn.close()

    return _query


@pytest.fixture
def execute(test_db):
    """Exécute une écriture sur la base de test (préparer un cas particulier).

    Les clés étrangères restent désactivées (défaut SQLite) pour pouvoir fabriquer des données incohérentes.
    """

    def _execute(sql, params=()):
        conn = sqlite3.connect(test_db)
        try:
            with conn:
                conn.execute(sql, params)
        finally:
            conn.close()

    return _execute


def make_state(ticket_id, **overrides):
    """État d'entrée du graphe pour un ticket du seed."""
    state = {
        "ticket": {
            "ticket_id": ticket_id,
            "customer_email": "client@example.com",
            "subject": "sujet",
            "body": "texte du client",
            "received_at": "2026-12-12T09:00:00",
        },
    }
    state.update(overrides)
    return state


@pytest.fixture
def state_for():
    return make_state


class FakeStructuredModel:
    """Remplace `model.with_structured_output(...)` : renvoie une sortie fixée et enregistre les appels."""

    def __init__(self, output=None):
        self.output = output
        self.calls = []

    def invoke(self, messages):
        self.calls.append(messages)
        return self.output


class FakeChatModel:
    """Remplace `model` : renvoie toujours le même message et enregistre les appels."""

    def __init__(self, answer="Voici la réponse."):
        self.answer = answer
        self.calls = []

    def invoke(self, messages):
        self.calls.append(messages)
        return AIMessage(content=self.answer)


@pytest.fixture
def fake_classifier(monkeypatch):
    fake = FakeStructuredModel(
        {"intent": "information", "urgency": "not_urgent", "tone": "calm"}
    )
    monkeypatch.setattr(nodes, "structured_model", fake)
    return fake


@pytest.fixture
def fake_refund_model(monkeypatch):
    fake = FakeStructuredModel({"action": "refund"})
    monkeypatch.setattr(nodes, "refund_model", fake)
    return fake


@pytest.fixture
def fake_chat_model(monkeypatch):
    fake = FakeChatModel()
    monkeypatch.setattr(nodes, "model", fake)
    return fake


@pytest.fixture
def node_graph():
    """Construit un mini-graphe START -> node -> END avec checkpointer (nécessaire pour `interrupt`)."""

    def _build(node):
        graph = StateGraph(OverallState)
        graph.add_node(node)
        graph.add_edge(START, node.__name__)
        graph.add_edge(node.__name__, END)
        return graph.compile(checkpointer=InMemorySaver())

    return _build


@pytest.fixture
def config():
    """Configuration LangGraph d'un fil de discussion (identifie le checkpoint)."""
    return {"configurable": {"thread_id": "test-thread"}}
