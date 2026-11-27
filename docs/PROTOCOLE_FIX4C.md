# Protocole — réaffinage du LLM sur le format v2 (NIST SP 800-61r3, entrée ancrée)

*Rédigé le 10/10/2026, avant toute construction de données et tout calcul ; à commiter avant la construction des données. Les règles et critères ci-dessous ne sont pas modifiés après exécution ; toute décision changée est déclarée dans la section « Écarts au protocole » du notebook concerné.*

**Modification déclarée du 10/10/2026, décidée avant tout entraînement ; aucun résultat LLM v2 vu** : jeu d'affinage agrandi, deux bases candidates, choix sur VAL, reprise sur Google Drive. Voir le § 7, qui prévaut sur les §§ 3 et 4 là où ils diffèrent.

**Écarts techniques d'exécution de 08d (Colab), déclarés le 11/10/2026, avant 08e** : aucun ne modifie les données, la recette ni les règles de choix. Voir le § 8 (résultats VAL et base retenue).

## 0. Référence

Les résultats des rapports ancres sont la référence et restent en lecture seule, avec une empreinte inchangée :
- NB08b v2 sur les 30 alertes TEST, graine 42 : `results/llm_v2/entrees`, `results/llm_v2/rapports`, `results/llm_v2/controle_sortie.csv` ;
- 08c : `results/metrics/fix4_fidelite_rapports*`.

Ce protocole entraîne un **nouvel adaptateur**. Le LLM actuel (TinyLlama + LoRA NB08b, GGUF `C:\PFE_IOT\llm_cache\merged\`) n'est ni modifié ni écrasé. Les 30 alertes TEST d'origine ne servent qu'à l'évaluation finale (§ 5).

## 1. Format du rapport v2 (hybride, ancré) — `src_fl/rapports_v2.py`

- **DETECT** est écrit par le code. C'est la section DETECT du rapport à gabarits, avec les faits vérifiés : classe, score, top 5 SHAP avec valeurs, pas d'attention, contexte ATT&CK « non une attribution », traçabilité. Le LLM ne la réécrit pas.
- **Le LLM rédige seulement trois sections** :
  - **ANALYSIS** : interprétation des 5 features à l'aide du glossaire, et prise en compte du score (sous 0,6, l'alerte est présentée comme « à confirmer ») ;
  - **RESPOND** et **RECOVER** : adaptés à la famille d'attaque.
- **Prompt** : il contient les faits de l'entrée (`rapports.prompt_utilisateur`, sans sa consigne finale), le niveau de confiance, le glossaire des 5 features et les actions RESPOND / RECOVER de la famille, issues des playbooks.
- **Génération en trois étapes** (glouton, `repeat_penalty` 1,15) :
  - le prompt se termine par l'en-tête `ANALYSIS` ;
  - le code ajoute ensuite les en-têtes `RESPOND` puis `RECOVER` ;
  - chaque étape s'arrête à tout autre en-tête ou en fin de génération.
- **Rapport final** : DETECT (code), puis ANALYSIS, RESPOND et RECOVER (LLM).
- **Évaluation** : le contrôle de sortie et la vérification des faits des rapports ancres (`rapports.controle_sortie`, `rapports.verifier_faits`) s'appliquent sans modification au rapport final complet.

## 2. Connaissances de référence (fichiers versionnés, sources citées)

- **`config/glossaire_features.json`** : les 39 features, avec la définition verbatim de Neto et al. (2023), Table 4 (copie PMC10346235), et un sens court pour le rapport. Les valeurs des rapports sont des moyennes sur la fenêtre de valeurs standardisées (StandardScaler, NB02), pas des unités physiques. IGMP n'a pas de ligne propre dans la Table 4 (note dans le fichier).
- **`config/playbooks.json`** : 9 familles (DDoS, DoS, Mirai, Recon, Spoofing/MITM, Web/injection, Brute force, Malware, BENIGN) et la famille de chacune des 34 classes. Pour chaque famille, des actions RESPOND et RECOVER, chacune avec sa source et sa catégorie NIST CSF 2.0 (RS.AN, RS.MI, RC.RP, RC.CO), plus une action « à confirmer » pour les scores sous 0,6. Sources :
  - NIST SP 800-61r3 (avril 2025) ;
  - CISA/FBI/MS-ISAC, *Understanding and Responding to DDoS Attacks* (21/03/2024) ;
  - CISA TA16-288A (Mirai) ;
  - CISA, *Securing Network Infrastructure Devices* ;
  - NIST SP 800-83r1 ;
  - NIST SP 800-81r3 (mars 2026, remplace SP 800-81-2, retiré) ;
  - NIST SP 800-63B (Rev. 4, § 3.2.2) ;
  - OWASP *Injection Prevention Cheat Sheet*.
- **Aucune action hors de ces fichiers** dans les cibles d'entraînement (tests).

## 3. Jeu d'affinage — `src_fl/llm_donnees_v2.py` (env_v2, sur le PC)

- **Modèle** : celui de `config/modele_demo.json` (SHA-256 vérifié).
- **TRAIN (entraînement)** : par classe prédite, 18 fenêtres (graine 42), environ 600 exemples au total. On prend d'abord jusqu'à 5 fenêtres de score < 0,6, puis jusqu'à 4 erreurs du modèle (classe prédite ≠ classe réelle, score ≥ 0,6), puis le reste tiré au hasard.
- **VAL (sélection)** : 90 fenêtres, une par classe prédite à tour de rôle (ordre des classes et fenêtres tirés, graine 43).
- **TEST n'est jamais utilisé pour construire ni pour choisir.** Ses fenêtres sont lues seulement pour leur empreinte SHA-256, afin d'exclure toute fenêtre TRAIN ou VAL identique à une fenêtre TEST. Un contrôle final vérifie qu'aucune fenêtre du jeu n'a d'empreinte TEST.
- **Chaque exemple** comprend :
  - l'explication `xai.expliquer_instance` (même fond SHAP que NB08a v2), avec **`nsamples` = 100 au lieu de 500 (écart déclaré, durée)** ;
  - l'entrée `rapports.construire_entree` ;
  - la cible `rapports_v2.cible`, construite uniquement à partir de l'entrée, du glossaire et des playbooks.
- **Reprise** : un exemple par ligne, écrit dès qu'il est calculé.
- **Sorties** (`results/llm_v2/affinage/`) :
  - `train.jsonl` et `val.jsonl` ;
  - `manifeste.json` (empreintes, comptes, exclusions) ;
  - `stats_classes.csv` ;
  - `fix4c_colab.zip`, à téléverser sur Colab et non versionné.

## 4. Entraînement — `notebooks/08d_finetune_colab_v2_rev3.ipynb` (Colab, GPU T4)

**Base** : TinyLlama-1.1B-Chat-v1.0, à la révision `fe8a4ea1…` du GGUF actuel.

**Réglages de NB08b v2** :
- QLoRA NF4 avec double quantification ;
- LoRA r = 32, α = 64, dropout 0,05, sur q, k, v, o ;
- 5 époques, lr 1e-4, warmup 15 %, cosine ;
- weight decay 0,01, max_grad_norm 0,3, `paged_adamw_8bit`, fp16, graine 42.

**Écarts déclarés** :
- `max_seq_length` 1536, au lieu de 768 : les exemples mesurés atteignent environ 1 400 jetons, et un exemple tronqué arrête le notebook ;
- lot 2 × accumulation 8 : même lot effectif de 16, mémoire du T4 ;
- un point de contrôle par époque, sans `load_best_model_at_end`.

**Sélection de l'époque, sur VAL seulement** :
1. les 2 époques de plus faible perte VAL sont évaluées sur les 90 exemples VAL : rapport final en trois étapes, conformité du contrôle de sortie ;
2. on retient la plus haute conformité ; en cas d'égalité, la plus faible perte VAL, puis la plus petite époque.

**Export** :
- fusion `merge_and_unload` en bfloat16 ;
- conversion `convert_hf_to_gguf.py --outtype q8_0` de llama.cpp, au commit `46ca246d…` du GGUF actuel ;
- `config/llm_v2_provenance.json` : base, révision, SHA-256 de l'adaptateur, époque, SHA-256 et taille du GGUF, empreintes des données.

**Placement** : `C:\PFE_IOT\llm_cache\v2_rev3\`. L'ancien GGUF n'est jamais écrasé. Vérification par `python -B -m src_fl.llm_rapports --verifier v2_rev3`.

## 5. Évaluation — `notebooks/08e_evaluation_llm_v2.ipynb` (env_v2 ; génération dans env_llm)

**Alertes TEST** :
- **A** : les 30 alertes d'origine, `xai.tirer_alertes` graine 42, vérifiées identiques ;
- **B** : 30 nouvelles alertes, graine 43, tirées sans les alertes A. Elles sont expliquées comme dans NB08a v2 (`nsamples` 500).

**Rapports comparés** :
- **gabarit** (A : d'origine ; B : recalculé) ;
- **LLM actuel**, pipeline des rapports ancres inchangé (A : rapports d'origine relus ; B : générés) ;
- **LLM v2**, `llm_rapports --modele v2_rev3`, sur A et B.

**Mesures** :
- contrôle de sortie et fidélité par fait avec le code de 08c, inchangé ;
- contrôle de cohérence : sur les alertes A, les valeurs recalculées pour le gabarit et le LLM actuel égalent celles de 08c ;
- faits de la section DETECT vérifiés séparément ;
- temps par rapport ;
- indicateurs descriptifs : part des lignes RESPOND / RECOVER identiques à une action des playbooks, sections LLM vides.

**Critères fixés à l'avance**, appliqués au LLM v2 sur les 60 alertes, avec les valeurs par jeu A / B rapportées :
1. conformité complète (contrôle de sortie) ≥ 90 % ;
2. MITRE conforme ≥ 95 % ;
3. taux moyen de faits non vérifiables inférieur à celui du LLM actuel sur les mêmes 60 alertes ;
4. aucun fait de DETECT contredisant l'entrée ;
5. **contenu rédigé par le LLM** (ajouté le 10/10/2026, avant tout calcul) : au moins 90 % des rapports LLM v2 remplissent deux conditions, mesurées sur les sections générées par le LLM, jamais sur DETECT ni sur les en-têtes ajoutés par le code (`rapports_v2.contenu_llm`) :
   - les sections ANALYSIS, RESPOND et RECOVER sont non vides, avec au moins 15 mots chacune (un mot contient au moins une lettre ou un chiffre) ;
   - au moins une ligne RESPOND reprend une action RESPOND des playbooks de la famille prédite, à l'identique après normalisation (puces, numérotation, point final, casse). L'action générique « à confirmer » ne compte pas.

   Les cibles d'entraînement des 33 classes d'attaque remplissent ce critère. La famille BENIGN, aux actions courtes, ne le remplit pas, mais une prédiction BENIGN n'est jamais une alerte (`xai.tirer_alertes`).

Un critère non atteint est rapporté tel quel. La section DETECT écrite par le code et les en-têtes imposés favorisent les critères 1, 2 et 4 par construction. Les critères 3 et 5 mesurent ce que le LLM rédige lui-même.

**Rapport affiché par la démo**, règle fixée maintenant :
- le LLM v2 s'il passe les cinq critères ;
- sinon le gabarit, avec le LLM actuel en option « expérimental ».

La décision est écrite dans `results/metrics/fix4c_resume.json` (`rapport_demo`).

**Sorties** :
- `results/llm_v2/fix4c/` (entrées B, rapports B, rapports LLM v2) ;
- `results/metrics/fix4c_comparaison_rapports.csv` ;
- `results/metrics/fix4c_resume.json` ;
- `results/figures/fix4c_comparaison_rapports.png`.

## 6. Ordre d'exécution

1. Commit du protocole et du code.
2. `python -B -m src_fl.llm_donnees_v2` (env_v2).
3. 08d sur Colab, puis placement des fichiers et vérification.
4. 08e (kernel env_v2).
5. Commit des résultats.

**Jamais lus ni réutilisés** : `09_llm_reports`, `docker/output/llm-reporter/*`, `results/metrics/09_*`.

## 7. Modification déclarée (10/10/2026) — décidée avant tout entraînement ; aucun résultat LLM v2 vu

À cette date, seuls 616 exemples d'affinage avaient été calculés (526 TRAIN, 90 VAL). Aucun modèle n'avait été entraîné et aucun rapport LLM v2 n'avait été généré.

**1. Jeu d'affinage agrandi** (`src_fl/llm_donnees_v2.py`) :
- **36 fenêtres par classe prédite** en TRAIN (au moins 30), au lieu de 18 : 1 011 exemples TRAIN.
  - Une classe qui a moins de fenêtres prédites les garde toutes. Comptes mesurés : SQLINJECTION 0, UPLOADING_ATTACK 3, RECON-PINGSWEEP 4, XSS 4, BACKDOOR_MALWARE 6, COMMANDINJECTION 8, BROWSERHIJACKING 15, DICTIONARYBRUTEFORCE 35.
  - Les strates sont inchangées : jusqu'à 5 scores faibles, puis jusqu'à 4 erreurs du modèle, puis le reste.
- **150 exemples VAL**, au lieu de 90 (même tirage à tour de rôle).
- **Les 616 exemples déjà calculés sont gardés** avec leurs identifiants. La sélection initiale est un préfixe de la sélection agrandie (mêmes graines et mêmes tirages, vérifié par le script). Les nouveaux exemples sont ajoutés à la suite.
- Toujours aucune fenêtre TEST (exclusion par empreinte et contrôle final inchangés).

**2. Deux bases candidates**, mêmes données et même recette QLoRA (§ 4) :

| Base | Révision | Gabarit | Licence |
|---|---|---|---|
| TinyLlama-1.1B-Chat-v1.0 | `fe8a4ea1…` | Zephyr | Apache 2.0 |
| Qwen2.5-1.5B-Instruct | `989aa798…` | ChatML | Apache 2.0 |

- Le gabarit de chaque base est reproduit par `rapports_v2.chat_prefixe(entree, fmt)`. Avant l'entraînement, 08d vérifie qu'il est identique à l'`apply_chat_template` du tokenizer de la base (vérifié localement pour les deux bases).
- **Écart déclaré** : les versions des bibliothèques Colab sont mises à jour (`transformers` 4.46.3, `peft` 0.13.2, `trl` 0.12.2, `accelerate` 1.1.1, `datasets` 3.1.0), Qwen2 demandant `transformers` ≥ 4.37. Les hyperparamètres sont inchangés.

**3. Règles fixées avant l'entraînement, sur VAL uniquement** :
- **Époque, pour chaque base** : parmi les 2 époques de plus faible perte VAL, la plus haute part de rapports VAL qui passent le critère 5 (§ 5) ; puis le plus faible taux de faits non vérifiables ; puis la plus faible perte VAL ; puis la plus petite époque. Cette règle remplace la conformité, assurée en grande partie par la structure.
- **Base** : la plus haute part de rapports VAL qui passent le critère 5 ; puis le plus faible taux de faits non vérifiables ; puis le plus petit modèle (nombre de paramètres).
- La base non retenue est rapportée avec ses scores VAL (`fix4c_entrainement.json`, `config/llm_v2_provenance.json`) et n'est jamais évaluée sur TEST. Seule la base retenue est exportée en GGUF Q8_0 et évaluée dans 08e.
- **Écart déclaré** : sur VAL, la génération se fait par lots de 8 (remplissage à gauche, fp16). Les conditions sont les mêmes pour toutes les époques et les deux bases. Sur TEST (08e), la génération se fait rapport par rapport avec llama.cpp.

**4. Colab** (`notebooks/08d_finetune_colab_v2_rev3.ipynb`) :
- les deux bases sont entraînées l'une après l'autre, puis évaluées sur VAL ;
- les points de contrôle, l'état (`etat.json`), les évaluations et le GGUF sont écrits sur Google Drive (`MyDrive/pfe_fix4c/`) ;
- après une déconnexion, il suffit de relancer toutes les cellules : les étapes terminées sont sautées et l'entraînement reprend au dernier point de contrôle.

**5. Exécution locale** : `llm_rapports.py` et 08e lisent la base retenue et son gabarit dans `config/llm_v2_provenance.json` (champs `base_retenue`, `base_model`, `chat_format`).

Tokenisation llama.cpp :
- **Zephyr** : BOS et correction de l'espace inséré après `</s>`.
- **ChatML** : jetons tels quels, sans BOS.

Un GGUF Qwen2.5-1.5B-Instruct officiel (Q8_0) a été chargé avec le llama-cpp-python 0.3.36 d'env_llm, sans mise à jour (§ 7, contrôle du 10/10/2026). Ses jetons de prompt sont identiques à ceux du tokenizer HF.

## 8. Écarts techniques d'exécution de 08d sur Colab (déclarés le 11/10/2026, avant 08e)

Ces écarts sont déclarés après l'exécution de 08d et avant toute évaluation TEST : 08e n'a pas été lancé et aucun rapport LLM v2 n'a été généré sur TEST. Aucun ne modifie les données, la recette d'entraînement (§ 4 et § 7) ni les règles de choix (§ 7, point 3).

**1. Mémoire GPU pendant le calcul de la perte VAL**
- Avec la valeur par défaut de `transformers` (lots d'évaluation de 8), le calcul de la perte VAL de Qwen2.5 dépassait la mémoire du T4.
- Ajouts dans 08d : `per_device_eval_batch_size=1` dans `SFTConfig`, et `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` (mode d'allocation de la mémoire CUDA).
- Les deux premiers essais Qwen2.5 ont été arrêtés avant tout point de contrôle. Ils ont été relancés depuis le début.
- TinyLlama a été entraîné avant cet ajout (session du 10/10/2026, nuit). Ses pertes VAL ont donc été calculées par lots de 8, la valeur par défaut. Celles de Qwen2.5 l'ont été par lots de 1.
- L'entraînement n'est pas touché (lot 2 × accumulation 8). La perte VAL sert seulement à comparer les époques d'une même base (§ 7, point 3). Pour TinyLlama, cette différence ne peut donc changer que le choix de ses 2 époques candidates. Elle n'intervient pas dans le choix de la base.

**2. Reprise sur plusieurs sessions Colab (quota)**
- L'entraînement a repris au dernier point de contrôle écrit sur Drive (§ 7, point 4). Le champ `reprise` de `fix4c_entrainement.json` vaut : TinyLlama-1.1B-Chat-v1.0 `false` ; Qwen2.5-1.5B-Instruct `true`. Le champ `duree_min_session` ne couvre que la dernière session.
- Pour relire nos propres points de contrôle depuis notre Drive, `torch.load` est appelé avec `weights_only=False` (cellule d'entraînement de 08d). Le remplacement vaut pour toute la session.
- Ces fichiers sont produits par ce notebook : source de confiance. Les adaptateurs LoRA sont lus au format safetensors.

**3. Contrôle d'empreinte des données à la reprise**
- `etat.json` n'enregistre que les empreintes de `train.jsonl` et `val.jsonl`. Le manifeste en contient cinq : ces deux fichiers, plus `config/mitre_mapping.json`, `config/glossaire_features.json` et `config/playbooks.json`.
- L'assertion d'origine comparait les deux ensembles. Elle échouait donc à toute reprise, même avec des données identiques. La comparaison porte désormais sur `train.jsonl` et `val.jsonl` seulement, comme l'état enregistré.
- À chaque session, les empreintes de `train.jsonl` et `val.jsonl` sont toujours vérifiées contre le manifeste. Elles sont identiques dans le manifeste, `fix4c_entrainement.json` et `config/llm_v2_provenance.json` : `508260be51d3e1de…` (TRAIN) et `351d24dae29b52ce…` (VAL).

**4. Téléchargement du GGUF**
- Le premier téléchargement du GGUF depuis Drive était corrompu. La vérification SHA-256 (`python -B -m src_fl.llm_rapports --verifier v2_rev3`) l'a refusé.
- Le fichier a été retéléchargé, puis vérifié : `tinyllama_fix4c_rev3_q8_0.gguf`, 1169808896 octets, SHA-256 `a8e29d27b7a2a27b…`, conforme à `config/llm_v2_provenance.json`.

**Résultats VAL et base retenue**

Les valeurs ci-dessous sont reprises par programme de `config/llm_v2_provenance.json` (champ `selection_val`) : `python -B analysis/fix4c_tableau_val.py --verifier` produit le tableau et vérifie qu'il est identique à celui-ci. Chaque ligne correspond à l'époque retenue pour la base, sur les 2 époques candidates.

| Base | Époque retenue | n VAL | Critère 5 | Faits non vérifiables (taux moyen) | Conformité | MITRE conforme | Perte VAL | Paramètres |
|---|---|---|---|---|---|---|---|---|
| **TinyLlama-1.1B-Chat-v1.0** (retenue) | 5 | 150 | 96,7 % | 0,19 % | 99,3 % | 99,3 % | 0,0655 | 1,10 G |
| Qwen2.5-1.5B-Instruct | 4 | 150 | 76,0 % | 0,64 % | 99,3 % | 99,3 % | 0,0841 | 1,54 G |

- **Base retenue par la règle du § 7, point 3 : TinyLlama-1.1B-Chat-v1.0** (`base_retenue` = `tinyllama`), époque 5.
- Un recalcul local de la règle (`llm_v2_colab.choisir_epoque` et `choisir_modele`) sur `fix4c_entrainement.json` donne la même époque pour chaque base et la même base.
- Qwen2.5-1.5B-Instruct n'est jamais évalué sur TEST.
