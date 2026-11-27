# analysis/ — Analyses complémentaires (04/10/2026)

Les scripts de ce dossier lisent les données du projet sans les modifier. Ils n'écrivent que dans `analysis/`.

## 1. Évaluation du modèle final du run Docker

- Script : `eval_docker_final_model.py`. Lancement : `python -B analysis/eval_docker_final_model.py` (Python système).
- Il importe la classe `MSCNN_BiLSTM_Attention` de `docker/agent/model.py` par `importlib`, sans exécuter le reste de
  l'agent, puis l'instancie en (39 variables, 15 pas, 34 classes). Il charge
  `docker/output/aggregator/final_global_model.pth` avec `strict=True` et l'évalue sur
  `data/processed/X_test.pkl` / `y_test.pkl`.
- Résultat : `10_docker_final_model_eval.json` (accuracy, F1-macro, F1 pondéré, F1 par classe avec support, nombre de
  paramètres, SHA-256 des poids et du jeu de test).
- Il s'agit du **modèle séquentiel du runtime Docker, évalué a posteriori sur TEST** : 241 891 paramètres, accuracy
  94,06 %, F1-macro 0,7592. Pour l'interprétation, voir `ERRATA_ET_PRECISIONS.md`, section 3.9.

## 2. Grille d'évaluation humaine du LLM — `llm_eval_humaine.csv`

### Contenu
Le fichier contient 10 rapports générés par le modèle **fine-tuné** (TinyLlama + LoRA v2), extraits tels quels de
`models/08b_colab_results_v2.json` (`comparisons[].response_ft`) :

- 3 rapports **expert** (DDoS, Injection, Recon), 3 **manager** (DoS, Mirai, Other), 3 **novice** (Mirai, Other, DDoS)
  et 1 **BENIGN** (expert) ;
- 10 incidents et 10 classes tous différents ;
- format : séparateur `;`, encodage UTF-8 avec BOM (s'ouvre directement dans Excel FR).

La colonne `technique_mitre_attendue` est l'identifiant **fourni dans le prompt** par NB08b. Pour 4 des rapports, la
table canonique du dashboard retient un autre identifiant : MIRAI-UDPPLAIN et MIRAI-GREETH_FLOOD (T0883 → T1498.001),
DNS_SPOOFING (T1557.004 → T1557) et DDOS-SLOWLORIS (T1499.002 → T1499). Voir `ERRATA_ET_PRECISIONS.md`, section 5.
Notez si le rapport reprend l'identifiant de NB08b et si cet
identifiant vous paraît correct.

### Consignes de notation (à remplir pour chaque ligne)

Lisez le rapport en vous mettant à la place du public indiqué dans `audience`.

| Colonne | Valeurs | Règle |
|---|---|---|
| `exactitude_technique_0_2` | 0 / 1 / 2 | **2** : technique MITRE et description de l'attaque correctes pour la classe. **1** : technique correcte mais description vague ou partiellement fausse. **0** : technique absente, fausse ou contredite par le texte. |
| `hallucination_oui_non_detail` | `oui : <détail>` / `non` | **oui** dès que le rapport affirme un fait absent du prompt et invérifiable (IP, horaire, nom de malware, données exfiltrées, appareil précis…) ou faux. Citez le passage. |
| `utilite_0_2` | 0 / 1 / 2 | **2** : un analyste ou un responsable peut agir directement (confinement, remédiation concrète). **1** : recommandations génériques. **0** : aucune action utile ou action dangereuse. |
| `lisibilite_pour_le_public_0_2` | 0 / 1 / 2 | **2** : vocabulaire et longueur adaptés au public (technique pour expert, impact métier pour manager, analogies simples pour novice). **1** : partiellement adapté. **0** : inadapté (jargon pour un novice, trop vague pour un expert). |
| `commentaire` | texte libre | Remarque utile : répétitions, texte coupé, mélange de langues, etc. |

Conseils :

- Notez chaque rapport indépendamment, sans regarder les scores automatiques de NB08b.
- Si possible, faites noter par 2 personnes et rapportez l'accord entre elles.
- Pour BENIGN, `exactitude_technique` = 2 si le rapport conclut à un trafic légitime sans inventer d'attaque.
