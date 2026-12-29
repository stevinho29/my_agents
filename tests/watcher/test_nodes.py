from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import Send

from watcher import nodes


def test_subject_splitter(fake_model):
    result = nodes.subject_splitter({"subject": "Onirologie"})

    assert [q.strip() for q in result["questions"]] == ["Q1", "Q2", "Q3"]
    # Le modèle reçoit le prompt du splitter puis le sujet
    system, human = fake_model.calls[0]
    assert isinstance(system, SystemMessage)
    assert system.content == nodes.SPLITTER_SYSTEM_PROMPT
    assert isinstance(human, HumanMessage)
    assert human.content == "Onirologie"


def test_assign_question_to_workers():
    sends = nodes.assign_question_to_workers({"questions": ["Q1", "Q2", "Q3"]})

    assert all(isinstance(s, Send) for s in sends)
    assert [s.node for s in sends] == ["worker"] * 3
    assert [s.arg for s in sends] == [
        {"question": "Q1"},
        {"question": "Q2"},
        {"question": "Q3"},
    ]


def test_worker(fake_model):
    result = nodes.worker({"question": "Q1"})

    # Une liste d'une seule chaîne, pour que le reducer operator.add puisse concaténer
    assert result == {"answers": ["Réponse à : Q1"]}
    assert all(isinstance(a, str) for a in result["answers"])
    assert fake_model.calls[0][0].content == nodes.WORKER_SYSTEM_PROMPT


def test_synthetizer(fake_model):
    result = nodes.synthetizer({"answers": ["A1", "A2"]})

    assert result == {"report": "RAPPORT FINAL"}
    # Les réponses sont jointes par le séparateur avant d'être envoyées au modèle
    human = fake_model.calls[0][-1]
    assert human.content == "A1\n\n---\n\nA2"
