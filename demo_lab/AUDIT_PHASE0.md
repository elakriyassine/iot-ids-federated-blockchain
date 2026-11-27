# demo_lab — sources de données

Fichiers lus par la console, tous en lecture seule.

| Contenu | Source |
|---|---|
| Fenêtres TEST de CICIoT2023 | `data/processed/` (non versionné, voir le README du dépôt) |
| Modèle de démonstration | `config/modele_demo.json` (SHA-256 vérifié au chargement) |
| Familles d'attaques et playbooks | `config/playbooks.json`, `config/mitre_mapping.json` |
| Explications globales | `results/metrics/08v2_*` |
| Rapports d'incident | serveur LLM v2 local (`demo_lab/llm_server/`) ou gabarit v2 de `src_fl/rapports.py` |
| Runs multi-agents | `docker/output/run_<scénario>/` (journaux, registres, contrat) |
| Preuve on-chain | chaîne Besu v2 sur `127.0.0.1:18545`, lecture seule |

Fichiers jamais ouverts : `docker/.env`, clés (`*.key`, `runtime_keys/`, `validator*/`), `secrets/`.
