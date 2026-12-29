# TODO : committer en production

Cocher `[x]` au fur et à mesure. Dernière mise à jour : 2026-12-22.

## P0 : avant toute utilisation sur de vrais dépôts

### Sûreté des actions git
- [ ] Validation humaine avant `apply_commits` (`interrupt()` : afficher le plan, attendre la confirmation)
- [ ] Mode dry-run (générer le plan sans rien commiter)
- [x] Échec partiel dans `apply_commits` : l'état est retourné avec les statuts, puis le nœud `rollback` annule tout (tout ou rien)
- [ ] Cas git à gérer : pas un dépôt git, branche sans commit, conflit de merge en cours, hook qui refuse le commit, `user.name` / `user.email` absents, `index.lock`
- [ ] Verrou par dépôt (pas deux runs simultanés sur le même dossier)
- [ ] `relative_path` accepte `..` : vérifier `resolve().is_relative_to(Path.home())`
- [ ] Fichiers supprimés ignorés par `_get_unstaged_files` (statut `D`) : ils ne sont jamais commités. Décider du comportement voulu

### Validation de la sortie du LLM
- [ ] Chaque fichier d'entrée dans exactement un commit ; commit de repli pour les fichiers non couverts
- [ ] Valider le titre (Conventional Commits, 72 caractères max) et relancer le LLM une fois s'il est invalide
- [ ] Rejeter un plan vide

### Données envoyées à l'API
- [ ] Scan de secrets avant envoi (gitleaks ou regex) : `.env` est exclu, pas les secrets écrits en dur
- [ ] Limites de taille par fichier et au total ; contenu vide ou tronqué pour `uv.lock`, fichiers minifiés, données volumineuses
- [ ] État par thread : `commits`, `file_paths`, `tool_results` s'additionnent d'un run à l'autre (`operator.add`) et `tool_rounds` ne repart pas à 0 ; réinitialiser au début du graphe

## P1 : observabilité
- [x] Traces LangSmith activées (`LANGSMITH_TRACING`, projet dédié) avec métadonnées : dépôt, modèle, version du prompt
- [ ] Logs structurés (JSON) avec `thread_id` / `run_id`, supprimer les `print` restants
- [ ] Journaliser les tours d'outils, le nombre de fichiers et de commits, les erreurs git avec leur `stderr`
- [ ] Métriques : tokens in/out, coût par run, latence par nœud, nombre de tours d'outils, taux d'échec de `apply_commits` (fait, voir `committer/metrics.py`) ; reste : taux de relance après titre invalide (dépend de la validation des titres, P0)
- [ ] Alertes : taux d'erreur, latence p95, coût par run (fait dans le code : coût et latence par run, échecs de nœud et de `apply_commits`, voir `ALERTS.md` ; reste : taux d'erreur et p95 à configurer sur le backend de logs / LangSmith)
- [x] Retour utilisateur : enregistrer si les commits proposés sont acceptés ou modifiés (métrique `plan_review`, voir `committer/feedback.py`)

## P1 : fiabilité
- [ ] `with_retry` sur l'appel LLM, `max_tokens` explicite, délai global par run
- [ ] Gérer quota dépassé / API indisponible avec un message clair
- [ ] Idempotence : relancer sur un dépôt déjà traité ne commite rien deux fois
- [ ] Configuration centralisée lue depuis l'environnement (modèle, `MAX_TOOL_ROUNDS`, limites de taille)

## P1 : tests
- [ ] Tests unitaires sur dépôts git temporaires : `_get_unstaged_files`, `_tool_cat`, `apply_commits` (modifié, supprimé, renommé, binaire, indexé)
- [ ] Tests du graphe avec faux LLM : boucle d'outils bornée, fichier inventé ignoré, plan incomplet
- [ ] Évaluation de la qualité des commits avec deepeval sur un jeu de dépôts de référence, à chaque changement de prompt ou de modèle
- [ ] CI : `ruff`, `mypy`, `pytest` à chaque push

## P2 : déploiement
- [ ] `langgraph build` + image Docker, checkpointer Postgres + Redis (`langgraph dev` n'est pas un mode de production)
- [ ] Authentification de l'API, gestion des secrets (clé Anthropic hors du `.env` local)
- [ ] Versions épinglées (`uv.lock`) et prompts versionnés
- [ ] README : installation, variables d'environnement, limites connues, reprise après un échec partiel
