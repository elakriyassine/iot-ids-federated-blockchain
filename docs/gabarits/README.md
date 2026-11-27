# Détection d'intrusions IoT par apprentissage fédéré, défense byzantine, système multi-agents et blockchain

Projet de fin d'études — Master Big Data, Intelligence Artificielle et Applications Avancées, Université Ibn Tofail
(Kénitra), soutenu en novembre deux mille vingt-six. Auteur : Yassine EL AKRI. Encadrante : Pr. Najat RAFALIA.

Des agents IoT entraînent ensemble un modèle de détection d'intrusions sans partager leurs
données (apprentissage fédéré). Ils se surveillent par un vote croisé avec confiance et exclusion, échangent par un
système multi-agents SPADE / XMPP et scellent chaque round sur une blockchain privée Hyperledger Besu. Chaque alerte
est expliquée (SHAP, attention), rattachée à MITRE ATT&CK et décrite dans un rapport d'incident hybride
(code + LLM local).

## Architecture en cinq couches

```
 CICIoT2023 ──► 1. Détection ──► 2. Apprentissage fédéré ──► 3. Système multi-agents ──► 4. Blockchain
                (MSCNN-BiLSTM-   (FedAvg+TL, défense         (SPADE / XMPP, FIPA-ACL,      (Besu QBFT,
                 Attention)       Vote_Confiance_v2)          messages signés)              FLTrustRegistry)
                      │
                      └──────────────► 5. Explicabilité et rapport (SHAP, attention, MITRE ATT&CK, LLM v2)
```

| Couche | Rôle | Code principal |
|---|---|---|
| Détection | Fenêtres de {{data.pas}} flux consécutifs, {{data.features}} variables, {{data.classes}} classes ; modèle MSCNN-BiLSTM-Attention ({{mod.params}} paramètres) | `notebooks/00`–`04`, `src_fl/modele.py` |
| Apprentissage fédéré et défense byzantine | {{fl.config}} sur {{fed.agents}} agents (ESP32, RPi_Zero, RPi_3, Jetson_Nano, Gateway) ; vote croisé, consensus à la majorité relative, confiance et exclusion | `notebooks/05`, `07_byzantine_v2`, `src_fl/simulation.py`, `src_fl/defenses.py`, `src_fl/attaques.py` |
| Système multi-agents | {{sma.agents}} agents IoT et un agrégateur SPADE ; messages FIPA-ACL sur XMPP (TLS vérifié), signés EIP-191 ; poids en safetensors via Redis protégé | `docker/fl_v2/`, `docker/docker-compose-fix3.yml` |
| Blockchain | Hyperledger Besu, consensus QBFT, {{f3.validateurs}} validateurs ; le contrat enregistre hash des mises à jour, votes, consensus, confiance, hash du modèle global et racine de Merkle de chaque round | `docker/besu/contracts/FLTrustRegistry.sol`, `docker/besu/` |
| Explicabilité et rapport | SHAP et attention temporelle de l'alerte affichée ; table MITRE ATT&CK unique ; rapport hybride : DETECT écrit par le code, ANALYSIS / RESPOND / RECOVER rédigées par TinyLlama-1.1B + LoRA (GGUF, llama.cpp, CPU) | `src_fl/xai.py`, `src_fl/mitre.py`, `src_fl/rapports_v2.py`, `config/mitre_mapping.json`, `config/playbooks.json` |

Trois interfaces Streamlit lisent ces résultats : `demo_lab/` (console SOC en deux pages), `demo_soc/` et `dashboard/`.

## Aperçu

### Page un — Centre de détection

*Centre de détection : flux, injection, trafic en direct.*

![Centre de détection](docs/images/p1_detection.png)

*Alertes et explication SHAP d'une alerte.*

![Alertes et explication SHAP](docs/images/p1_shap.png)

*Rapport d'incident hybride généré par le LLM v2.*

![Rapport d'incident hybride](docs/images/p1_rapport.png)

### Page deux — Système fédéré

*Système fédéré : pilotage, rounds, sept phases d'un round.*

![Système fédéré](docs/images/p2_federe.png)

*Scores du modèle global, confiance des agents, votes croisés.*

![Scores, confiance et votes](docs/images/p2_confiance.png)

*Réseau SPADE / Redis / Besu et preuve blockchain par round.*

![Réseau et preuve blockchain](docs/images/p2_blockchain.png)

*Tentative de falsification détectée.*

![Falsification détectée](docs/images/p2_falsification.png)

## Résultats

Tous les chiffres sont lus dans les fichiers de résultats du dépôt (`docs/chiffres_v2.py`, vérifiés par
`docs/verifier_chiffres.py`).

**Détection (modèle centralisé, jeu de test de {{data.n_test}} fenêtres)** — `results/metrics/04_main_mscnn_test_metrics.json`

| Mesure | Valeur |
|---|---|
| Accuracy | {{det.acc}} |
| F1 pondéré | {{det.f1_pondere}} |
| F1-macro | {{det.f1_macro}} |

**Apprentissage fédéré** — `results/metrics/05_comparison_cent_fed.csv`, `results/metrics/05_per_client.csv`

F1-macro fédéré {{fed.f1_arrondi}} (accuracy {{fed.acc_arrondi}}), soit {{fed.ratio_pct}} du F1-macro centralisé ({{fed.f1_cent}}), Non-IID modéré, {{fed.agents}} agents
({{fl.config}} : {{fed.f1}} / {{fed.f1_cent}} = {{fed.ratio}}).

**Défense byzantine (simulation, F1-macro test moyen sur {{b.n_graines}} graines)** — `results/metrics/07v2_synthese.csv`

| Scénario | FedAvg | Vote_Confiance_v2 |
|---|---|---|
| sans attaque | {{b.0att.fedavg}} | {{b.0att.v2}} |
| bruit gaussien (un attaquant) | {{b.1att_bruit_gaussien_r1.fedavg}} | {{b.1att_bruit_gaussien_r1.v2}} |
| sign-flip (un attaquant) | {{b.1att_sign_flip_r1.fedavg}} | {{b.1att_sign_flip_r1.v2}} |
| collusion (deux attaquants) | {{b.2att_collusion_r1.fedavg}} | {{b.2att_collusion_r1.v2}} |

**Runs Docker multi-agents + Besu ({{f3.n_scenarios}} scénarios, {{f3.2att_collusion_r1.rounds}} rounds chacun)** — `results/metrics/fix3_resume.json`,
`results/metrics/09v2_resume.json`

- registres conformes à la chaîne : {{f3.ok.c_onchain_et_registres}} scénarios sur {{f3.n_scenarios}} ; aucun message non signé accepté, aucun agent honnête exclu ;
- collusion : les deux attaquants sont exclus au round {{f3.2att_collusion_r1.exclusion}} ;
- vérification indépendante (NB09 v2) : {{n9.2att_collusion_r1.rounds_ok}} rounds conformes sur {{n9.2att_collusion_r1.rounds}} et {{n9.2att_collusion_r1.falsif_ok}} falsifications détectées sur {{n9.2att_collusion_r1.falsif}}, pour chaque
  scénario ;
- limite : dans le run Docker, l'attaquant sign-flip n'est pas détecté (effet de plateforme Windows / Linux,
  `docker/RESULTATS_FIX3.md`).

**Rapports d'incident ({{f4c.llm_v2.n}} alertes du jeu de test)** — `results/metrics/fix4c_resume.json`

| Rapport | Conformité complète | Faits non vérifiables |
|---|---|---|
| LLM initial (NB08b) | {{f4c.llm.conformite}} | {{f4c.llm.nv}} |
| LLM v2 (hybride) | **{{f4c.llm_v2.conformite}}** | {{f4c.llm_v2.nv}} |

## Technologies

- **Python** : PyTorch, scikit-learn, NumPy, pandas, SHAP
- **Apprentissage fédéré et multi-agents** : simulation FedAvg / FedProx, SPADE (XMPP, FIPA-ACL), Prosody, Redis,
  safetensors, signatures `eth_account` (EIP-191)
- **Blockchain** : Hyperledger Besu (QBFT), Solidity, web3.py
- **LLM** : TinyLlama-1.1B-Chat + adaptateur LoRA (QLoRA sur Colab), quantifié GGUF Q8_0, servi par llama.cpp
- **Interfaces** : Streamlit, Plotly
- **Déploiement** : Docker Compose ; scripts PowerShell (Windows)

## Structure du dépôt

```
config/          chemins (paths.py), modèle de démonstration, table MITRE, playbooks, provenance du LLM
notebooks/       00 construction du dataset → 09 vérification des runs (un notebook par étape)
src_fl/          code commun : modèle, simulation fédérée, attaques, défenses, XAI, rapports, MITRE
docker/          runtime multi-agents (fl_v2/), Besu et contrat (besu/), Prosody, compose, scripts de run
  output/        fichiers des 3 runs Docker v2 de référence (journaux, registres, résultats)
demo_lab/        console SOC Streamlit (2 pages) et serveur LLM local (llm_server/)
demo_soc/        interface SOC en 4 pages
dashboard/       tableau de bord Streamlit
demo/            scripts de lancement et d'arrêt (PowerShell)
analysis/        évaluations complémentaires
docs/            protocoles, guide de soutenance, registre et vérification des chiffres
explication/     guides pédagogiques (PDF) et figures
results/         métriques, figures, runs de la simulation byzantine, entrées / sorties des rapports LLM
tests/           tests unitaires et d'intégration (unittest)
```

## Installation

Développé et testé sous Windows avec Python `3.11.8`.

```powershell
git clone https://github.com/elakriyassine/iot-ids-federated-blockchain.git C:\PFE_IOT\pfe_iot_v2
py -3.11 -m venv C:\PFE_IOT\env_v2
C:\PFE_IOT\env_v2\Scripts\python.exe -m pip install -r C:\PFE_IOT\pfe_iot_v2\requirements-v2.txt
```

- Les chemins du projet sont relatifs à la racine (`config/paths.py`) ; `PFE_V2_ROOT` permet d'imposer une autre
  racine.
- Plusieurs scripts et tests supposent les environnements `C:\PFE_IOT\env_v2` et, pour le serveur LLM,
  `C:\PFE_IOT\env_llm` (llama-cpp-python, transformers ; versions dans l'en-tête de `requirements-v2.txt`).
- Runs multi-agents : Docker Desktop, puis `docker/GUIDE_RUN_V2.md`. Copier `docker/.env.example` vers `docker/.env`
  et générer les clés avec `docker/v2_keys.py` ; aucun secret n'est versionné.

### Dataset CICIoT2023

Le dataset n'est pas inclus (plusieurs Go). Placer les {{data.fichiers}} fichiers CSV `Merged01.csv` … `Merged63.csv` de
CICIoT2023 dans :

```
data/raw/Merged01.csv … data/raw/Merged63.csv
```

Puis exécuter `notebooks/00_dataset_construction.ipynb` et `notebooks/02_preprocessing.ipynb`, qui produisent
`data/processed/` (fenêtres, partitions, normalisation).

### Modèles

Les poids ne sont pas versionnés (seul `models/04_best_main_config.json` l'est). Ils sont produits par les notebooks
dans `models/` : `main_model.pth` (NB04), `05_fl_config.json` et `05_final_fl_model.pth` (NB05), `scaler.pkl`,
`label_encoder.pkl`, `feature_names.pkl`, `class_weights_normalized.pkl` (NB02), etc.

Le LLM v2 est attendu en GGUF dans `C:\PFE_IOT\llm_cache\merged\` (variable `PFE_LLM_CACHE` pour un autre dossier) ;
son nom et son SHA-256 sont dans `config/llm_v2_provenance.json`. L'adaptateur est entraîné par
`notebooks/08d_finetune_colab_v2_rev3.ipynb` (Colab, GPU T4).

## Tests

```powershell
C:\PFE_IOT\env_v2\Scripts\python.exe -B -m unittest discover -s tests -p "test_*.py"
C:\PFE_IOT\env_v2\Scripts\python.exe -B -m unittest discover -s demo_lab/tests
C:\PFE_IOT\env_v2\Scripts\python.exe -B -m unittest discover -s dashboard -p "test_*.py"
C:\PFE_IOT\env_v2\Scripts\python.exe -B docs\verifier_chiffres.py
```

Une partie des tests a besoin des données, des modèles et des fichiers produits localement par les runs Docker
(`data/`, `models/`, `docker/shared_v2/`, contrats déployés) : sans eux, ces tests échouent ou sont ignorés. Les tests
d'intégration sont activés par des variables d'environnement (`FIX3_INTEGRATION=1`, `FIX3B_SMA=1`, …), décrites en
tête de chaque fichier de test.

## Licence

MIT, voir [`LICENSE`](LICENSE).

## Documents

- `docs/ONE_PAGER.md` : le projet en une page
- `ERRATA_ET_PRECISIONS.md` : précisions sur les chiffres et leur source
- `docker/GUIDE_RUN_V2.md` : lancer les runs multi-agents, la vérification et les démos
- `docker/PROTOCOLE_FIX3.md`, `docker/RESULTATS_FIX3.md` : protocole et résultats des runs Docker v2
- `docs/PROTOCOLE_FIX4.md`, `docs/PROTOCOLE_FIX4C.md` : protocoles des rapports et du LLM v2
