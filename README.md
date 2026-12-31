# my-agents

Projet d'apprentissage de LangGraph : trois agents construits avec LangChain et Claude (Anthropic).

| Agent | Rôle | Dossier |
|---|---|---|
| `committer` | Découpe les modifications non commitées d'un dépôt git en commits atomiques, après validation humaine. C'est l'agent le plus avancé. | `committer/` |
| `ticket_automation` | Classe des tickets de support e-commerce, répond aux questions ou traite les demandes de remboursement (avec validation humaine). | `ticket_automation/` |
| `watcher` | Découpe un sujet en questions, les traite en parallèle, puis en tire un rapport. | `watcher/` |

Les trois graphes sont déclarés dans `langgraph.json`.

## Prérequis

- Python 3.12 ou plus
- [uv](https://docs.astral.sh/uv/)
- Une clé d'API Anthropic
- Git (pour `committer`)

## Installation

```bash
uv sync
```

Créer un fichier `.env` à la racine (il est ignoré par git) :

```bash
ANTHROPIC_API_KEY=...
ANTHROPIC_MODEL=claude-sonnet-4-6        # optionnel, c'est la valeur par défaut

# Traces LangSmith (optionnel)
LANGSMITH_API_KEY=...
LANGSMITH_TRACING=true
LANGSMITH_PROJECT=committer
```

### Variables d'environnement

| Variable | Rôle | Défaut |
|---|---|---|
| `ANTHROPIC_API_KEY` | Clé d'API Anthropic | obligatoire |
| `ANTHROPIC_MODEL` | Modèle utilisé par les agents | `claude-sonnet-4-6` |
| `LANGSMITH_API_KEY`, `LANGSMITH_TRACING`, `LANGSMITH_PROJECT` | Traces LangSmith | désactivé sans clé |
| `COMMITTER_DATABASE_URI` | Base Postgres de `committer`, prioritaire sur SQLite si joignable. Utiliser une base distincte de celle du serveur LangGraph. Sans effet sous ce serveur, qui impose sa propre persistance | non défini (SQLite) |
| `COMMITTER_DB_PATH` | Base SQLite des checkpoints et du store de `committer` (`:memory:` pour une base jetable) | `.committer/committer.sqlite` |
| `ALERT_MAX_COST_USD` | Seuil d'alerte du coût d'un run `committer` | `0.50` |
| `ALERT_MAX_RUN_LATENCY_S` | Seuil d'alerte de la durée d'un run `committer` | `120` |

## Lancer les agents

```bash
uv run langgraph dev
```

Le serveur local ouvre LangGraph Studio, où l'on peut lancer chaque graphe, voir les interruptions et y répondre. `langgraph dev` n'est pas un mode de production.

## Commandes Make

| Commande | Effet |
|---|---|
| `make install` | Installe les dépendances (`uv sync`) |
| `make start-dev` ou `make up` | Lance le serveur local (`uv run langgraph dev`) |
| `make format` | Formate et corrige le code des trois agents et de `tests/` (black, isort, `ruff check --fix --unsafe-fixes`) |
| `make lint` | Vérifie le style des trois agents et de `tests/` avec ruff, black et isort |
| `make pre-commit` | Lance les hooks pre-commit sur tous les fichiers |
| `make test` | Lance les tests avec la couverture des trois agents (rapport dans `coverage.xml`) |
| `make check` | Lint puis tests |
| `make build-agent-x agent=<nom>` | Construit l'image Docker `<nom>:latest` (`langgraph build`) |
| `make push-agent-x agent=<nom>` | Pousse l'image `<nom>:latest` avec `docker push` |

Les commandes `build-agent-x` et `push-agent-x` demandent Docker.

## Tests

```bash
uv run pytest
```

Les tests n'appellent pas l'API : le LLM est remplacé par des faux modèles, et ceux de `committer` travaillent sur des dépôts git temporaires.

## committer

### Fonctionnement

```
path_analyser → exclude_files → generate_list_of_commits ⇄ execute_tools
                                          │
                                          ▼
                                   apply_commits → rollback (si échec)
```

1. **`path_analyser`** : vérifie le dépôt. Le chemin est relatif au dossier personnel (`~`) ; le dépôt doit exister, avoir un remote, aucun conflit en cours et aucun `index.lock`.
2. **`exclude_files`** : liste les fichiers modifiés ou non suivis, en écartant ceux du `.gitignore` et la liste d'exclusion (`.env`, `.venv`, `.vscode/`, `.pytest_cache/`, `.deepeval/`, `.langgraph_api/`).
3. **`generate_list_of_commits`** : envoie à Claude l'arborescence du dépôt et le contenu des fichiers, et récupère une liste de commits (titre et fichiers). Claude peut demander la lecture d'autres fichiers avec l'outil `cat` (`execute_tools`), au plus `MAX_TOOL_ROUNDS` (3) fois. Chaque fichier doit se trouver dans un commit, sinon le run échoue. `uv.lock` est tronqué pour limiter les tokens.
4. **`apply_commits`** : si `dry_run` est vrai, le plan n'est pas appliqué. Sinon le graphe s'interrompt et attend la validation de l'utilisateur, puis exécute `git add` et `git commit` pour chaque commit.
5. **`rollback`** : si un commit échoue, tout est annulé (tout ou rien).

### Entrée

```json
{ "relative_path": "learning/mon_projet", "dry_run": true }
```

`dry_run` n'a pas de valeur par défaut : s'il est absent, `apply_commits` applique le plan, après validation. Pense à le passer explicitement.

### Validation du plan

L'interruption de `apply_commits` envoie `{"message": ..., "commits": [...]}`. On reprend le graphe avec l'une de ces réponses :

| Réponse | Effet |
|---|---|
| `true` | plan accepté tel quel |
| `false` | plan rejeté, rien n'est commité |
| `{"commits": [{"title": "...", "files": ["a.py"]}]}` | plan modifié par l'utilisateur, appliqué à la place de la proposition |

La réponse est validée par un modèle Pydantic (`PlanReview`, dans `committer/feedback.py`) : titre non vide, au moins un fichier par commit, aucune clé inconnue. Une réponse invalide relance l'interruption avec le détail des erreurs dans `errors`. Après 3 réponses invalides, le plan est rejeté.

### Échec partiel et rollback

`apply_commits` mémorise le HEAD avant le premier commit. Si un `git add` ou un `git commit` échoue, les commits suivants passent à `canceled`, puis `rollback` remet HEAD à sa position d'origine (`git reset --soft`) et déstage uniquement les fichiers du plan. Les modifications restent dans le répertoire de travail, et les fichiers que l'utilisateur avait stagés lui-même ne sont pas touchés.

Statuts d'un commit : `pending`, `done`, `staging_failed`, `commit_failed`, `canceled`, `rollbacked`.

### Observabilité

- **Logs** : JSON, un objet par ligne sur la sortie standard, avec `thread_id` et `run_id` (`committer/log_config.py`, fonction `format_log`).
- **Métriques** : logs avec `event="metric"` (`committer/metrics.py`) : tokens en entrée et en sortie, coût estimé, latence par nœud (`node_latency_ms`), tours d'outils, échec de `apply_commits`, nombre de commits annulés, décision de l'utilisateur sur le plan (`plan_review`: accepté, modifié ou rejeté). Le coût vient de la table `MODEL_PRICES` de `committer/const.py`, qui ne contient que `claude-sonnet-4-6` : à vérifier et à compléter.
- **Alertes** : logs `ERROR` avec `event="alert"` pour un coût ou une durée trop élevés, un échec de nœud ou de `apply_commits`, un rollback raté. Voir `ALERTS.md`, qui décrit aussi les alertes à configurer sur le backend (taux d'erreur, latence p95).
- **Traces LangSmith** : avec `LANGSMITH_TRACING=true`, les traces portent les métadonnées `model`, `prompt_version` (hash du prompt système) et `repo`.

### Limites connues

La liste complète est dans `TODO.md`. Les principales :

- Pas de verrou par dépôt : deux runs simultanés sur le même dossier ne sont pas protégés.
- Le titre des commits n'est pas validé (Conventional Commits, 72 caractères) et le LLM n'est pas relancé s'il est invalide.
- Les fichiers supprimés ne sont jamais commités.
- Aucun scan de secrets avant l'envoi à l'API : seuls `.env` et la liste d'exclusion sont écartés.
- Pas de limite de taille par fichier, sauf `uv.lock`.
- Certains champs d'état (`commits`, `file_paths`, `tool_results`) s'additionnent d'un run à l'autre sur un même thread.
- Pas de `with_retry` sur l'appel au LLM ni de délai global par run.
- Le rollback ne protège pas contre un hook git qui modifie des fichiers ni contre une écriture concurrente dans le dépôt.

## ticket_automation

Classe un ticket (`intent`, `urgency`, `tone`), puis :

- **`information`** : répond à partir de la politique e-commerce (`ticket_automation/docs/politique_ecommerce.md`).
- **`refund`** : décide d'un remboursement automatique ou d'une escalade humaine (`human_review`, par interruption).

Les commandes et les tickets viennent d'une base SQLite (`ticket_automation/ticket_automation.db`), remplie par `ticket_automation/seed.py` à l'import de l'agent.

## watcher

Découpe un sujet en questions (`subject_splitter`), les répartit en parallèle entre des `worker`, puis les réponses sont rassemblées par `synthetizer`.

## Structure

```
committer/           agent de commits (nœuds, prompts, métriques, logs, validation)
ticket_automation/   agent de tickets e-commerce
watcher/             agent de recherche parallèle
tests/               tests par agent (faux LLM, dépôts git temporaires)
langgraph.json       déclaration des graphes
ALERTS.md            alertes du committer
TODO.md              passage en production du committer
```
