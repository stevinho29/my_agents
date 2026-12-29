# Alertes du committer

Les alertes sont des logs JSON au niveau `ERROR` avec `event="alert"` et un champ `alert`.
Les métriques sont des logs avec `event="metric"` (voir `committer/metrics.py`).

## Dans le code (par run)

Seuils réglables par variable d'environnement.

| `alert`                | Condition                                                  | Seuil                                      |
|------------------------|------------------------------------------------------------|--------------------------------------------|
| `run_cost_high`        | coût estimé du run                                         | `ALERT_MAX_COST_USD` (0.50)                |
| `run_latency_high`     | somme des latences des nœuds (attente humaine exclue)      | `ALERT_MAX_RUN_LATENCY_S` (120)            |
| `apply_commits_failed` | un commit a échoué dans `apply_commits`                    | n/a                                        |
| `node_failed`          | un nœud lève une exception (champ `node`)                  | n/a                                        |

## À configurer sur le backend de logs ou LangSmith (plusieurs runs)

Ces règles ne peuvent pas être calculées dans un run isolé.

- **Taux d'erreur** : part des runs avec `node_failed` ou `apply_commits_failed` (moyenne de la métrique `apply_commits_failed`) > 5 % sur 1 h.
- **Latence p95** : p95 de la métrique `node_latency_ms` par `node`, ou de la durée des runs dans LangSmith, au-dessus de la limite choisie sur 1 h.
- **Coût** : somme de `run_cost_usd` par jour au-dessus du budget.

Où envoyer les alertes (Slack, e-mail, PagerDuty) dépend du backend choisi : à décider.
