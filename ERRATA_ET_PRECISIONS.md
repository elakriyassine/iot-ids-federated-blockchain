# ERRATA ET PRÉCISIONS — PFE FL-IDS-IoT (04/10/2026, mis à jour le 05/10/2026)

Ce document fait foi pour les chiffres du projet. Il corrige les documents antérieurs au 17/09/2026 et
précise certains points de l'état du projet à cette date. Chaque affirmation indique le
fichier qui la prouve. Aucune expérience n'a été relancée ; seules l'évaluation de la section 3.9 et la ré-évaluation
TEST du modèle principal (section 2, inférence seule) sont nouvelles (lecture seule des données).

**Modèle principal du projet : MSCNN_BiLSTM_Attention, graine 42 (229 603 paramètres), F1-macro TEST 0,8245.**
Le run Docker actuel (17-18/09/2026) utilise encore une architecture CNN_BiLSTM_Attention (section 3.3) ; il sera
aligné par le runtime v2.

---

## 1. Chiffres officiels

### 1.1 Modèle de détection retenu : MSCNN_BiLSTM_Attention (seed 42, 229 603 paramètres)

| Mesure | Validation | Test | Source |
|---|---:|---:|---|
| F1-macro | **0,8564** | **0,8245** | `results/metrics/04_all_results.csv` (ligne MSCNN_BiLSTM_Attention) ; TEST ré-évalué dans `results/metrics/04_main_mscnn_test_metrics.json` |
| Accuracy | 95,74 % | **95,44 %** | idem |
| F1 pondéré | 0,9570 | 0,9540 | idem |

- **0,8564 / 95,74 % sont des scores de VALIDATION.** Les documents qui les présentent comme « F1 test » se trompent.
  Le chiffre test à citer est **0,8245 (accuracy 95,44 %)**.

### 1.2 Multi-seed (VALIDATION uniquement, graines 42 / 123 / 2026)

| Modèle | F1-macro val. moyen | Écart-type | Graines (42 / 123 / 2026) | Source |
|---|---:|---:|---|---|
| MSCNN_BiLSTM_Attention | **0,8553** | 0,0123 | 0,8564 / 0,8424 / 0,8670 | `results/metrics/04_multiseed.csv`, `04_multiseed_runs.csv` |
| CNN_BiLSTM_Attention | 0,8267 | 0,0049 | 0,8308 / 0,8280 / 0,8212 | idem |
| MSCNN_Attention | 0,8162 | 0,0107 | 0,8283 / 0,8083 / 0,8119 | idem |
| CNN_Attention | 0,7862 | 0,0323 | 0,7999 / 0,7494 / 0,8094 | idem |

### 1.3 Autres références

| Modèle | F1 val. | F1 test | Acc. test | Source |
|---|---:|---:|---:|---|
| XGBoost (meilleur ML) | 0,5977 | 0,6041 | **77,91 %** | `results/metrics/03_baselines_ml.csv` |
| CNN_BiLSTM_Attention (seed 42) | 0,8308 | 0,8327 | 95,60 % | `results/metrics/04_all_results.csv`, `04_main_test_metrics.csv` |

- L'accuracy test de XGBoost est 77,91 %, et non 94,88 % comme l'écrivent les anciens documents.
- `results/metrics/04_main_test_metrics.csv` et `results/metrics/04_best_report.json` (macro 0,8327, accuracy
  95,60 %) correspondent à **CNN_BiLSTM_Attention**, le candidat automatique de NB04, et **pas** au modèle retenu.

---

## 2. Choix du modèle (NB04)

- **Règle automatique de NB04** (`notebooks/04_modele_dl.ipynb`, cellule 21) : `candidate_name = 'CNN_BiLSTM_Attention'`
  est fixé à l'avance ; il est retenu s'il est au rang DL ≤ 5 en validation seed 42 et si son écart multi-seed avec
  le meilleur est < 0,03. Ici l'écart vaut 0,0286, d'où le choix automatique de CNN_BiLSTM_Attention
  (`models/04_best_main_config_BACKUP.json`, `selection_reason`).
- **Modification manuelle (16/08/2026)** : `models/04_best_main_config.json` désigne maintenant
  `main_model = MSCNN_BiLSTM_Attention` (`date_selection_manuelle: 2026-08-16`). `models/main_model.pth` contient bien
  un MSCNN (229 603 paramètres ; même SHA-256 que `mscnn_bilstm_attention_seed42.pth`). L'ancien modèle CNN_BiLSTM est
  conservé dans la v1 (`models/main_model_BACKUP_cnn_bilstm_att.pth`, 241 891 paramètres, non copié dans la v2 ; son
  équivalent `cnn_bilstm_attention_seed42.pth` l'est), et la configuration d'origine dans
  `models/04_best_main_config_BACKUP.json`.
- **Justification, sur la VALIDATION seulement** (`results/metrics/04_multiseed*.csv`) : MSCNN a la meilleure moyenne
  multi-seed (0,8553 contre 0,8267, soit +0,0286). Ses trois graines (0,8424 à 0,8670) dépassent toutes les trois
  graines de CNN_BiLSTM (0,8212 à 0,8308). En contrepartie, son écart-type est plus élevé (0,0123 contre 0,0049).
- **Le score test n'a pas servi au choix** (`test_used_for_selection: false`). Par transparence : en test,
  CNN_BiLSTM_Attention (0,8327) dépasse MSCNN (0,8245). L'ordre est inversé par rapport à la validation.
- **Sélection déclarée (05/10/2026)** : NB04 contient maintenant, juste après la règle d'origine (laissée
  intacte avec sa sortie), une section « Sélection finale du modèle principal » (cellules 22-23, id
  `final-selection-method` / `final-selection-code`). Elle rappelle le résultat de la règle d'origine, déclare
  le critère final comme **écart au protocole d'origine** (meilleur F1-macro moyen VAL sur 3 graines), fixe la
  **graine de référence 42** (point de départ de NB05, NB06 et NB07 ; la graine 2026 a le meilleur VAL, 0,8670) et
  ré-évalue `mscnn_bilstm_attention_seed42.pth` sur TEST (inférence seule) → `results/metrics/04_main_mscnn_test_metrics.json`.
- **Configuration cohérente** : `models/04_best_main_config.json` est régénéré par cette cellule. Tous ses champs
  (`main_model`, `architecture`, `architecture_source`, `checkpoint_source`, scores VAL et TEST) désignent MSCNN
  graine 42, et le champ `provenance_selection` garde la trace de la règle d'origine. L'ancienne incohérence
  (`architecture` = CNN_BiLSTM_Attention) est donc résolue. `04_best_main_config_BACKUP.json` est inchangé.
- La sortie historique de la cellule d'évaluation TEST de NB04 (`04_main_test_metrics.csv`, `04_best_report.json`,
  `04_confusion_matrix.npy`) porte toujours sur CNN_BiLSTM_Attention : ces fichiers ne sont pas modifiés.

---

## 3. Run Docker / Besu (17-18/09/2026)

### 3.1 Attaque byzantine de jetson
- Il s'agit d'une **inversion des poids**, pas des gradients. Après l'entraînement local, chaque tenseur du
  `state_dict` est remplacé par `-tensor` (`docker/agent/trainer.py`, lignes 61-70, `byzantine_type == "signflip"`).
- Elle commence au **round 4** : jetson est `REJECTED` à partir du bloc 4 dans les 5 ledgers
  (`docker/output/*/blockchain_*.json`), et son poids d'agrégation vaut 0,2 aux rounds 1-3, puis il est absent des
  poids à partir du round 4 (`docker/output/aggregator/aggregator_log.json`). Le tableau de `docker/README.md` indique
  aussi « SignFlip from round 4 ». La valeur `BYZANTINE_START_ROUND` se trouve dans `docker/.env`, qui n'a pas été lu.

### 3.2 Confiance et exclusion
- Score de jetson du round 1 au round 10 : 1,0 / 1,0 / 1,0 / 0,85 / 0,70 / 0,55 / 0,40 / 0,25 / 0,10 / 0,10. Exclusion
  au **round 9** (`excluded_agents`, ledgers).
- **Le seuil est 0,20**, et non 0,10 : c'est la valeur par défaut de `TrustContract` (`docker/aggregator/contracts.py`,
  `threshold: float = 0.2`). Le comportement observé le confirme : pas d'exclusion à 0,25 (R8), exclusion à 0,10 (R9).
  0,10 est le **score final** de jetson (100/1000 on-chain, `excluded: true`,
  `docker/besu/deployments/final_10round_onchain_audit_20260918.json`).

### 3.3 Modèle du runtime Docker
- La classe `docker/agent/model.py::MSCNN_BiLSTM_Attention` est **séquentielle** (conv1 → conv2 → BiLSTM 2 couches →
  attention → fc), sans branches multi-échelles parallèles.
- Instanciée avec (39, 15, 34), elle compte **241 891 paramètres**, exactement le nombre de CNN_BiLSTM_Attention de
  NB04 (`results/metrics/04_all_results.csv`). Le vrai MSCNN_BiLSTM_Attention de NB04 en compte 229 603. Le nom de la
  classe Docker est donc trompeur.
- **Le run Docker actuel (17-18/09/2026) a donc tourné avec une architecture CNN_BiLSTM_Attention**, et non avec le
  modèle principal MSCNN_BiLSTM_Attention. Cela reste vrai **jusqu'au runtime v2**, qui alignera le runtime Docker sur
  le modèle principal. Les chiffres Docker (section 3.9) ne doivent pas être présentés comme ceux du modèle principal.

### 3.4 Les 5 ledgers applicatifs
- Chaque `docker/output/<agent>/blockchain_<agent>.json` contient **11 blocs** (genèse + 10 rounds).
- Champs **identiques** dans les 5 ledgers, pour les 11 blocs : `votes`, `consensus`, `trust_scores`,
  `evaluation_matrix`, `accepted/rejected/excluded_agents`, `model_global_hash`, `n_transactions`.
- Champs **différents** : `contract_logs`, et par conséquent `merkle_root` local, `hash` et `previous_hash`. Les
  `contract_logs` diffèrent par leurs **horodatages**, mais aussi par leur **contenu** : chaque ledger enregistre le
  `cast_votes` de son propre agent (le `params_hash` et le résultat diffèrent).
- C'est pour cette raison qu'une **racine Merkle canonique** a été introduite
  (`docker/shared/canonical_consensus_merkle.py` : votes triés, consensus et trust, sans logs ni horodatages).
  Recalculée le 04/10/2026, elle est **identique dans les 5 ledgers pour les 11 blocs** et **égale à
  `canonical_merkle_root` on-chain pour R1-R10** (`final_10round_onchain_audit_20260918.json`). Les rounds 1 à 3 ont la
  même racine (`eaf6b023…`) parce que leurs votes, consensus et trust sont identiques.
- `model_global_hash` est identique dans les sources suivantes, pour les 10 rounds : `aggregator_log.json`, on-chain,
  et les 5 ledgers.
- `last_hash` des 5 ledgers (16 premiers caractères) :

| Ledger | last_hash |
|---|---|
| esp32 | `3db971319cc0b740…` |
| gateway | `9063278b5148aae1…` |
| jetson | `e10b47558beb9eef…` |
| rpi3 | `9192d6e339aa19d7…` |
| rpizero | `08ee7da84887a979…` |

### 3.5 Transactions Besu : « 60/60 » ne concerne que l'agrégateur
- **60/60** correspond aux transactions de l'**agrégateur** : 6 par round × 10 rounds, 0 échec, 7 623 915 gas,
  latence moyenne de 6 434 ms (`docker/besu/deployments/final_10round_blockchain_pfe_metrics_20260918_000851.json`).
  Dans ce fichier, `votes_registered` et `hashes_registered` valent 0, car il ne compte pas les transactions des agents.
- **Votes des agents enregistrés on-chain : 192** (`actual_votes` = `expected_votes` : 20 par round pour R1-R9, puis
  12 au R10, où jetson est exclu ; `final_10round_onchain_audit_20260918.json`). Chaque vote est une transaction
  `submitVote` (`docker/besu/blockchain_bridge.py`).
- **Hashes de modèle soumis par les agents : 49** (10 par agent, 9 pour jetson). Ils sont comptés dans les lignes
  « model hash recorded on-chain » de `docker/besu/deployments/final_10round_logs_20260918_001245.txt`, car le fichier
  d'audit ne contient pas de compteur de hashes.
- **Total réel : 60 + 192 + 49 = 301 transactions.**

### 3.6 Services réellement lancés
- **`llm-reporter` n'a pas tourné pendant le run final** : `docker/docker-compose-besu-final.override.yml` le place,
  avec `dashboard`, dans le profil `aux`, et la commande du run « core » ne passe pas `--profile aux`. Le log du run
  ne contient que des lignes `agent-*-1` et `aggregator-1`.
- `docker/docker-compose.yml` déclare 10 services : redis, prosody, 5 agents, aggregator, llm-reporter et dashboard.
  Les 4 validateurs Besu tournent à part.

### 3.7 Rôle de Besu et agrégation réelle
- **Besu fonctionne en mode shadow** : il enregistre sans piloter le FL (« passive audit recorder… NEVER blocks »,
  `docker/besu/fl_shadow_adapter.py`). Les décisions sont prises hors chaîne.
- **L'agrégation réelle est une moyenne pondérée par trust × nombre de votes ACCEPT reçus**, calculée sur les seuls
  agents acceptés (`docker/aggregator/aggregator.py`, `weighted_aggregate`). Exemple : poids de 0,2 pour chacun des
  5 agents aux rounds 1-3, puis 0,25 pour chacun des 4 agents honnêtes (`aggregator_log.json`).
- **TrimmedMean et Krum n'ont pas tourné dans Docker** : aucune occurrence de trimmed, krum ou median dans
  `docker/agent/` ni dans `docker/aggregator/`. Ils n'existent que dans NB07 (`models/07_byzantine_config.json`). La
  docstring de `fl_shadow_adapter.py` qui mentionne une « trimmed aggregation » est inexacte.

### 3.8 Les 111 vérifications de « Verify on Blockchain » (`demo_soc/services/chain_service.py`, `verify`)
- 10 rounds × 5 contrôles de round : `roundMerkleRoot` = racine canonique, `roundGlobalModelHash` = hash du ledger,
  `roundActiveCount`, `roundVoteCount`, `roundExpectedVoteCount` → **50**.
- 10 rounds × 5 agents × `wasActiveInRound` → **50**.
- Au round 10 : `roundGlobalModelHash` = re-hash de `final_global_model.pth` → **1**.
- État final : 5 agents × (`getTrust`, `isExcluded`) → **10**.
- **Total : 50 + 50 + 1 + 10 = 111.**

### 3.9 Évaluation a posteriori du modèle final Docker (nouvelle, 04/10/2026)
Il s'agit du **modèle séquentiel du runtime Docker, évalué a posteriori sur TEST**
(`analysis/eval_docker_final_model.py` → `analysis/10_docker_final_model_eval.json`) :

| Élément | Valeur |
|---|---|
| Poids | `docker/output/aggregator/final_global_model.pth`, chargement `strict=True` réussi |
| SHA-256 du .pth | `28576474b0117aeefda74b4862b70b0a91fd9c11d2f533d37785752fcf9c85fd` |
| Paramètres | 241 891 |
| Fenêtres de test | 23 136 (`data/processed/X_test.pkl`) |
| **Accuracy test** | **94,06 %** |
| **F1-macro test** | **0,7592** |
| F1 pondéré test | 0,9392 |
| Classes à F1 = 0 | 6 (BACKDOOR_MALWARE, COMMANDINJECTION, RECON-PINGSWEEP, SQLINJECTION, UPLOADING_ATTACK, XSS ; 1 à 2 fenêtres de test chacune) |

Ce chiffre n'est pas comparable terme à terme avec le 0,8245 de NB04 : l'architecture, le protocole (10 rounds,
partitions par device, attaque à partir du R4) et l'entraînement diffèrent.

---

## 4. NB06 — Confidentialité différentielle

- **Le multi-seed a été interrompu** : `multiseed_skipped: true`, motif « Arrete pour economiser 22h CPU »
  (`models/06_dp_config.json`). Les résultats NB06 portent sur une seule graine (42). La phrase de conclusion du
  notebook qui affirmait le contraire a été corrigée le 04/10/2026 (cellule 30).
- **Config retenue (DP stricte)** : `Adaptive_Project`, sélectionnée au round 10 sous la contrainte ε ≤ 2,0. Son
  **ε réel max est 1,9983** (δ = 1e-5, C = 1,0). F1 val. 0,2034, F1 test 0,2043, accuracy test 64,00 %
  (`results/metrics/06_dp_selection_round10.csv`, `06_test_final_descriptive.csv`). L'ε de 7,84 cité dans les anciens
  documents ne figure dans aucun résultat NB06.
- **DP stricte ou Post-FL** :
  - `Strict_DP_FromScratch` (ici Adaptive_Project) : toutes les mises à jour sont faites sous DP-SGD depuis une
    initialisation aléatoire. C'est la seule garantie DP de bout en bout.
  - `Post_FL_DP_FineTuning` : fine-tuning DP-SGD à partir de `05_final_fl_model.pth`, entraîné **sans** DP
    (`notebooks/06_differential_privacy.ipynb`, cellules 0 et 18). Son ε de 1,9983 au round 10
    (`06_post_fl_dp_history.csv`) ne couvre que la phase de fine-tuning. **Ce n'est pas une garantie DP stricte.**
    F1 val. 0,7524, F1 test 0,8044, accuracy test 95,24 %.
  - Référence sans DP : `Strict_NoDP_FromScratch`, F1 test 0,7293.

---

## 5. NB08b — LLM (TinyLlama-1.1B + QLoRA)

- **Modèle** : `TinyLlama/TinyLlama-1.1B-Chat-v1.0`, QLoRA 4 bits NF4, r = 32, α = 64 (`models/08b_llm_config.json`).
  Il ne s'agit pas de LLaMA-3.1-8B.
- **Dataset** : **408 exemples générés par templates**, soit 34 classes × 4 confiances (0,85 / 0,90 / 0,95 / 0,99)
  × 3 audiences (`notebooks/08b_finetune_colab_v2.ipynb`, cellules 7-8 ; 346 en entraînement et 62 en validation selon
  `models/08b_colab_results_v2.json`).
- **Holdout** : 20 scénarios × 3 audiences = 60 comparaisons. Les **classes sont les mêmes**, seules les **confiances
  changent** (0,87 / 0,92 / 0,96 / 0,98). Le protocole est décrit comme « unseen-confidence scenarios; all classes
  seen » (cellule 18, `dataset_info.holdout_protocol`).
- **« MITRE 100 % »** mesure la restitution de la technique **fournie dans le prompt** : on vérifie seulement que
  l'ID ou le nom MITRE est présent dans la réponse (`compute_mitre_awareness`, cellule 20). Ce n'est pas une
  identification autonome de la technique. Score de base 35,3 % → FT 100 %.
- **« NIST »** mesure la **présence de mots-clés ou titres de section** (preparation, detection, containment… ; ou
  summary / business impact / required response), sans juger la qualité du contenu (`compute_nist_compliance`).
  Score 0,194 → 0,981.
- **Fidélité globale** : part des 5 variables SHAP fournies qui sont citées dans la réponse : **0,313 → 0,333**
  (+0,02 seulement ; `models/08b_llm_config.json`).
- **Écarts de mapping MITRE** entre NB08b (`build_ciciot_mitre_mapping`, cellule 5) et la table canonique du
  dashboard (`dashboard/utils/blockchain_utils.py`, `MITRE_MAP`). Sur 34 classes, 7 diffèrent :

| Classe | NB08b (appris par le LLM) | Dashboard (canonique) |
|---|---|---|
| DDOS-HTTP_FLOOD | T1498.001 | T1499.002 |
| DDOS-SLOWLORIS | T1499.002 | T1499 |
| DNS_SPOOFING | T1557.004 | T1557 |
| MIRAI-GREETH_FLOOD | T0883 (ATT&CK for ICS) | T1498.001 |
| MIRAI-GREIP_FLOOD | T0883 (ATT&CK for ICS) | T1498.001 |
| MIRAI-UDPPLAIN | T0883 (ATT&CK for ICS) | T1498.001 |
| RECON-HOSTDISCOVERY | T1046 | T1018 |

BENIGN vaut `NONE` dans NB08b et n'a pas de technique dans le dashboard : c'est équivalent. Les justifications du
dashboard sont dans `MITRE_PROVENANCE` (même fichier).

---

## 6. NB08a — XAI

- Explications calculées sur le **modèle fédéré MSCNN-BiLSTM-Attention** (même architecture que le modèle
  principal) : SHAP (KernelExplainer), PFI, attention et ECS portent sur **`models/05_final_fl_model.pth`**, le modèle
  FL de NB05 (229 603 paramètres, F1 test 0,7921 ; `models/08a_shap_config.json`, `model_explained`), et non sur les
  poids centralisés graine 42 du modèle principal. Rien n'a été recalculé.
- Fidélité (K = 5) : masquer les 5 variables SHAP fait tomber le F1 de 0,7901 à 0,4002, contre 0,5929 pour un
  masquage aléatoire, soit un ratio de 1,98 (`results/metrics/08a_fidelity_check.csv`). ECS global : 0,8749.
- **demo_lab** recalcule un **SHAP LIVE** sur le modèle de détection MSCNN_BiLSTM_Attention seed 42
  (`models/mscnn_bilstm_attention_seed42.pth`). Il utilise une approximation de Shapley par permutations de
  Monte-Carlo, car le paquet `shap` n'est pas installé (`demo_lab/core/xai_live.py`). Ses chiffres ne sont donc pas
  censés égaler ceux de NB08a.

---

## 7. Limites et perspectives

- **Fenêtres construites par classe** : une fenêtre ne mélange jamais deux classes. Les classes rares sont complétées
  par répétition (`np.resize`) (`notebooks/02_preprocessing.ipynb`, cellule 8).
- **Chevauchement** : SEQ_LEN = 15, STRIDE = 7, donc deux fenêtres consécutives partagent 8 lignes (cellule 1).
- **Classes quasi absentes du test** : 1 fenêtre pour BACKDOOR_MALWARE, RECON-PINGSWEEP, UPLOADING_ATTACK et XSS ;
  2 pour COMMANDINJECTION et SQLINJECTION ; 3 pour BROWSERHIJACKING (`results/metrics/04_best_report.json`,
  `support`). Leur F1 est très instable et pèse fortement sur le F1-macro.
- **Corpus** : les **25 000 premières lignes** de chacun des 63 fichiers CICIoT2023 (`LINES_PER_FILE = 25_000`,
  `notebooks/00_dataset_construction.ipynb` ; `strategie_validee: head`, 1 575 000 lignes,
  `data/processed/00_dataset_construction_report.json`). Ce n'est pas un échantillonnage aléatoire.
- **Redis sans authentification + pickle** : `redis.Redis(host, port)` sans mot de passe, et `pickle.loads` sur les
  données lues dans Redis (`docker/agent/comms.py`, `docker/aggregator/comms.py`). N'importe quel conteneur du réseau
  peut donc injecter du code. Le mot de passe XMPP était aussi écrit en dur (corrigé depuis, voir la section 8).
- **Agrégateur de confiance** : un processus unique recalcule le consensus et les poids. Besu, en mode shadow, ne
  l'empêche pas d'agréger autrement.
- **Devices simulés** : l'hétérogénéité vient des limites CPU/mémoire Docker et de `NETWORK_DELAY_MS`
  (`docker/README.md`).
- **Un seul Byzantin** dans le run Docker (jetson). Le cas de 2 attaquants n'a été étudié que dans NB07 (phase 2).

---

## 8. Secrets

- Aucune clé privée ni aucun mot de passe n'est versionné. `docker/.env`, `docker/besu/.env`, `docker/besu/secrets/`,
  `runtime_keys/`, `validator*/key` et `docker/xmpp_pki/` sont exclus par `.gitignore` ; `docker/.env.example` et
  `docker/besu/.env.example` donnent seulement les noms des variables.
- `docker/besu/test_round_sync_and_hardening.py` (test 31) lit `BESU_TEST_PRIVATE_KEY` et se met en *skip* si la
  variable est absente.
- Le mot de passe XMPP est lu dans `docker/.env` par `docker/agent/agent.py` et `docker/prosody/register_agents.sh`,
  sans valeur par défaut : l'agent s'arrête s'il est absent.
- Les comptes de test sont ceux d'un réseau Besu local (chainId 1337), sans valeur réelle.

<!-- FIX4b:debut (section generee par docs/generer_docs.py) -->
## 9. Précisions pour la v2

Les sections précédentes restent valables pour l'historique (run Docker v1 décrit plus haut). Pour la v2 :

- **Modèle.** Un modèle unique, MSCNN-BiLSTM-Attention (229 603 paramètres), dans la simulation, le runtime Docker et les démos. Il est fixé dans `config/modele_demo.json` (lu, jamais réécrit ; SHA-256 `2b4e31284edc653a…`) : F1-macro validation 0,8564, test 0,8245.
- **Runs multi-agents.** Les runs de la v2 sont les 3 runs Docker v2 (`docker/output/run_<scénario>/`, `docker/RESULTATS_FIX3.md`).
  - Critères (c), (d) et (e) satisfaits partout ; (a') satisfait pour 2 scénarios sur 3.
  - Les écarts sont expliqués : plateforme Windows / Linux, ordre de tirage du bruit corrigé pour les runs futurs, entraînement non reproductible.
  - Les pages FL Security et Intelligence du dashboard montrent encore le run v1, signalé comme historique ; le système v2 est sur les pages « Système v2 ».
- **NB09 v2.** `notebooks/09_fl_chain_mas_v2.ipynb` écrit sous de nouveaux noms (`results/metrics/09v2_*`, `results/figures/09v2_*`). Les sorties `09_*` de l'ancien NB09 ne sont ni lues ni écrites.
- **Rapport d'incident.** Rapport hybride du LLM v2 : DETECT écrit par le code, ANALYSIS, RESPOND et RECOVER rédigées par le LLM. Le choix des démos est lu dans `results/metrics/fix4c_resume.json` (`rapport_demo` = `llm_v2`, 5 critères sur 5). Sans serveur LLM v2, le rapport à gabarits est affiché comme tel.
- **Verify on Blockchain.** Le lecteur lit la chaîne v2 (port `18545`) avec l'interpréteur de `C:\PFE_IOT\env_v2`. Il n'interroge que le contrat épinglé de chacun des trois runs Docker v2. Les références locales viennent des registres du run : racines de Merkle recalculées, hash des modèles globaux, votes, confiance et exclusions. L'environnement v1 `env_besu` n'est plus utilisé.
- **Paramètres du protocole dans le dashboard.** Ils sont lus dans `src_fl/config_byzantin.json` (`protocole_agents`), source unique de la v2 ; `docker/.env` n'est plus ouvert. Les empreintes épinglées de `docker/agent/contracts.py` et de `FLTrustRegistry.sol` sont celles des fichiers actuels, inchangés depuis le run Docker v2.
- **Mode présentation de demo_lab.** La mini-simulation utilise un sign-flip ×20, affiché à l'écran. Avec la valeur commune ×5 (`src_fl/config_byzantin.json`), le vote ne rejette pas l'attaquant ; les tests de rejet utilisaient déjà la même intensité.
- **Environnement des démos.** Python de `C:\PFE_IOT\env_v2`, pour SHAP sur l'instance affichée et pour la lecture de la chaîne.
<!-- FIX4b:fin -->

## 10. Démo de soutenance (demo_lab, 12/10/2026)

Aucun résultat n'est modifié (notebooks, `results/`, protocoles, `RESULTATS_FIX3.md`) ; seules l'interface de `demo_lab`, ses tests et les documents de démonstration changent.

- **Rapport du LLM v2 : traitement d'affichage.** La génération s'arrête à une limite de jetons ; la dernière ligne d'une section rédigée par le LLM peut donc être une phrase coupée (par exemple « Model confidence 100.0%: the evidence above supports »). À l'affichage seulement, `demo_lab` masque la dernière ligne d'une section rédigée par le LLM quand elle ne se termine pas par une ponctuation finale (`.`, `!`, `?`, `…`), et le signale sous la section. Le texte complet reste dans le résultat, s'affiche dans l'expander « Texte brut », et c'est sur lui que porte le contrôle de sortie. La génération (`src_fl.llm_rapports.generer_v2`, code de 08e) et les rapports évalués dans 08e ne changent pas. Règle : `demo_lab/core/report_v2.py`.
- **Mode présentation.** Le sign-flip de démonstration de la section 9 n'est plus utilisé : le mode présentation simule la collusion (RPi_Zero + Gateway, scénario lu dans `results/byzantin_v2/runs`), avec la valeur commune de `src_fl/config_byzantin.json` et la défense Vote_Confiance_v2 (majorité relative), exécutées par l'implémentation unique du projet (`src_fl.defenses`, contrats de `docker/agent/contracts.py`, entraînement local de NB05 `src_fl.simulation.entrainer_local`). La simulation de la démo utilise de petits sous-ensembles par agent : ses rounds de rejet et d'exclusion peuvent différer de ceux du run Docker, affichés à côté. La valeur de la section 9 est relue par `docs/chiffres_v2.py` dans `demo_lab/views/presentation.py` dans une version antérieure (commit b4e386e du dépôt de développement).
- **Explications.** Les valeurs globales affichées par `demo_lab` sont celles de NB08a v2 (`results/metrics/08v2_*`), calculées sur le modèle de `config/modele_demo.json`, le même que la détection ; les valeurs de NB08a v1 (modèle FL de NB05) ne sont plus affichées.
- **Rapport d'incident.** Un seul rapport : le rapport hybride du LLM v2, ou le gabarit v2 de `src_fl/rapports.py` (évalué dans 08c / 08e) si le serveur ne répond pas. Les onglets des rapports par audience (NB08b) et l'ancien gabarit en français ne sont plus affichés.
- **Barre d'état.** Redis et Prosody sont présentés comme l'infrastructure du run multi-agents, avec leur état réel ; arrêtés, ils ne sont pas une erreur, car la démo rejoue le run depuis ses fichiers.

## 11. Console SOC de soutenance (demo_lab, 12/10/2026)

Aucun résultat n'est modifié ; seules l'interface de `demo_lab`, ses tests, le point d'accès du serveur LLM et les documents de démonstration changent.

- **Ce que montre la console, et selon quelle règle.** Les familles d'attaques injectables sont celles dont au moins une classe a un F1 TEST (NB04) ≥ 0,95 et au moins 20 fenêtres TEST ; les fenêtres sont tirées au hasard avec une graine fixe, jamais triées selon la réussite du modèle. Le menu des agents malveillants reprend les configurations de NB07 v2 (Vote_Confiance_v2, graine 42) où les attaquants sont exclus au plus tard au round 8 et aucun honnête ne l'est, pour une attaque que la console exécute. L'inversion d'étiquettes passe la règle NB07 v2, mais dans la console (600 fenêtres TRAIN par agent, 10 rounds), Gateway n'est jamais rejeté : elle n'est pas proposée. Les limites (sign-flip, classes rares, écarts entre plateformes) restent décrites dans les sections précédentes et dans le mémoire ; la console ne les affiche pas.
- **Vocabulaire.** Chaque bloc porte une ligne de source vraie (« trafic IoT réel CICIoT2023 (jeu TEST), diffusé en flux », « run multi-agents Docker + Besu du 09/10/2026 », « calculé à l'instant », « lu sur la blockchain à … ») ; l'étiquette de provenance détaillée (LIVE, EMPIRICAL REPLAY, PRECOMPUTED, ON-CHAIN …) est dans l'info-bulle « ⓘ provenance » et dans la légende. Le trafic n'est jamais présenté comme capturé en direct sur un réseau.
- **Rapport du LLM v2 section par section.** Le serveur sert `POST /rapport_v2_flux` : la génération est la même (`src_fl.llm_rapports.generer_v2`, code de 08e, inchangé) ; un observateur transmet chaque section dès que llama.cpp l'a produite. La règle d'affichage de la section 10 (dernière ligne coupée masquée) s'applique ; le texte complet reste consultable.
- **Repli quand un service ne répond pas.** Rapport par le gabarit v2, indiqué comme tel ; vérification on-chain enregistrée à la fin du run, avec la date du fichier, jamais présentée comme une lecture de la chaîne.
- **Sécurité des échanges.** Les messages forgés sont vérifiés par `docker/fl_v2/transport.Canal`, le code des agents du run, avec des clés de démonstration générées en mémoire.
