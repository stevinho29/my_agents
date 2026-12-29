from watcher.agent import agent


def test_full_graph(fake_model):
    graph = agent()

    result = graph.invoke({"subject": "Onirologie"})

    assert result["subject"] == "Onirologie"
    assert [q.strip() for q in result["questions"]] == ["Q1", "Q2", "Q3"]
    # Un worker par question ; l'ordre n'est pas garanti en parallèle
    assert sorted(result["answers"]) == [
        "Réponse à : Q1",
        "Réponse à : Q2",
        "Réponse à : Q3",
    ]
    assert all(isinstance(a, str) for a in result["answers"])
    assert result["report"] == "RAPPORT FINAL"

    # 1 appel splitter + 3 workers + 1 synthèse
    assert len(fake_model.calls) == 5
    # La synthèse est appelée une seule fois, avec les 3 réponses
    synth_input = fake_model.calls[-1][-1].content
    assert synth_input.count("---") == 2
    for q in ("Q1", "Q2", "Q3"):
        assert f"Réponse à : {q}" in synth_input
