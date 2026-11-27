# Protocole — baselines ML équitables sur les mêmes fenêtres que le DL

*Rédigé le 23/10/2026, avant tout calcul ; à commiter avant l'exécution de `notebooks/03r_controle_baselines_ml_v2.ipynb` et de `notebooks/03b_baselines_ml_fenetres.ipynb`. Les choix ci-dessous ne sont pas modifiés après exécution. Tout écart constaté à l'exécution est ajouté à la fin (« Écarts au protocole »), avec sa date.*

## 0. Statut et motivation

- Aujourd'hui, la comparaison ML / DL n'est pas à unité égale : NB03 entraîne 6 modèles ML sur **une ligne** (39 features), XGBoost sans poids de classes ; NB04 entraîne les modèles DL sur des **fenêtres 15 × 39**, avec une perte pondérée par `models/class_weights_normalized.pkl`.
- Ce protocole ajoute une comparaison à unité égale. Il **ne modifie ni le dataset, ni les fenêtres, ni aucun notebook ou résultat existant** : NB02, NB03, NB04 et leurs sorties (`results/metrics/03_baselines_ml.csv`, `04_*`, tableau global de NB04), NB05 à NB09, runs Docker v2, rapports ancres, XAI-1000 restent tels quels et sont lus seulement. Tout est écrit dans des fichiers nouveaux.
- Aucun `fit` de scaler ni d'encodeur : les artefacts de NB02 et les fenêtres de NB04 sont réutilisés tels quels, vérifiés par empreinte SHA-256.
- Code : `src_fl/fix10_ml_fenetres.py` (empreintes, chemins, reprise, chargement des lignes copié de NB03), `notebooks/03r_controle_baselines_ml_v2.ipynb`, `notebooks/03b_baselines_ml_fenetres.ipynb`.
- Environnement : `env_v2` (noyau Jupyter `env_v2`), `python -B`, `PYTHONDONTWRITEBYTECODE=1`.
- Tous les résultats sont rapportés tels qu'ils sortent, y compris s'ils sont meilleurs ou moins bons que le DL.

## 1. Données

### 1.1 Fenêtres (03b) — exactement celles de NB04

NB04 (cellules 3 et 26) lit `data/processed/X_train.pkl`, `X_val.pkl`, `X_test.pkl` et `y_train.pkl`, `y_val.pkl`, `y_test.pkl` (`np.float32` et `np.int64`), et `models/class_weights_normalized.pkl` pour la perte.

| Fichier | Forme | SHA-256 |
|---|---|---|
| `data/processed/X_train.pkl` | (107 956, 15, 39) float32 | `ef1438321b7c82ad3aa55aeb160dc331916ae56e131a8e2e027e7da7a8ae1bcc` |
| `data/processed/X_val.pkl` | (23 136, 15, 39) float32 | `9fffd449f00e3dd18ec7f08a8990ca224bbad0a002eee5b483ea7072ee4bdad0` |
| `data/processed/X_test.pkl` | (23 136, 15, 39) float32 | `57a25d74693903e4abd8fe27dae21cf565dd87bd5b6127cd098cfdb4dd88d98e` |
| `data/processed/y_train.pkl` | (107 956,) int64 | `0974178e0192678c4b79c2ec71c88644df5289ac8fee5fd42fe5161b184bbd14` |
| `data/processed/y_val.pkl` | (23 136,) int64 | `7c029c8769194be03a63e5988fd87970c1d5ea9125fe5a5539e109fe89bff65d` |
| `data/processed/y_test.pkl` | (23 136,) int64 | `3054b5b31f8a4abafc9fc291257a72c9b0bf6b671eda36a05686b51d68dec5af` |
| `models/class_weights_normalized.pkl` | (34,) float32 | `496c4367fe462d84817a77920488dede464cf931581a9c89231eaca777ae85bd` |
| `models/feature_names.pkl` | 39 noms | `76cce89972b9ee57cc2a1a61634841e76f0425af1084e5e5b0f7fdf0fd37b94a` |
| `models/label_encoder.pkl` | 34 classes | `d8e579adb0703206a45b8a573de16167fc741f34e7bab9c37d5ecedfdd335f2c` |

Le notebook 03b vérifie ces empreintes avant tout chargement et s'arrête au moindre écart. `X_test.pkl` et `y_test.pkl` ne sont **chargés** qu'après le gel du classement VAL (§ 4) ; leur empreinte est vérifiée dès le début (lecture des octets, sans désérialisation).

Contrôles : formes ci-dessus, valeurs finies, 34 classes présentes en TRAIN, poids de forme (34,) finis et positifs.

### 1.2 Normalisation (vérifiée dans NB02 et NB04)

- NB02 (cellule 6) ajuste un `StandardScaler` **sur les lignes TRAIN uniquement** et l'applique aux lignes VAL et TEST ; les pseudo-séquences 15 × 39 (stride 7, intra-classe) sont construites ensuite (cellule 9) **à partir des lignes déjà normalisées**.
- NB04 utilise ces fenêtres sans autre transformation (`np.asarray(..., dtype=np.float32)`).
- Les modèles ML de 03b reçoivent donc **exactement les mêmes valeurs normalisées** que le DL. Aucune normalisation supplémentaire n'est appliquée.

### 1.3 Poids de classes

`class_weights_normalized.pkl` (NB02, cellule 10) : `compute_class_weight('balanced')` sur les étiquettes des **fenêtres** TRAIN, plafonné à 10 × le poids minimal, puis divisé par sa moyenne (moyenne 1 ; min 0,148, max 1,481). Ce sont les poids de la perte du DL (NB04, cellule 3).

### 1.4 Lignes (03r et modèle complémentaire)

Le chargement de NB03 (cellule 4), repris avec les mêmes étapes et les mêmes contrôles d'empreinte dans `src_fl/fix10_ml_fenetres.py :: charger_lignes_nb03` (03r garde, lui, la cellule de NB03 telle quelle) : CSV `data/processed/dataset_complet.csv`, nettoyage de NB02, empreintes du manifeste NB02, `split_indices.pkl`, `feature_names.pkl`, `label_encoder.pkl`, `scaler.pkl` (`transform` uniquement). Empreintes vérifiées :

| Fichier | SHA-256 |
|---|---|
| `data/processed/dataset_complet.csv` | `3b0b75b4d59fbbb3a47c23a41bfb829a13c1e9fd24f7c79dd5a88a82faf9f719` |
| `data/processed/split_indices.pkl` | `83602bc73cc50f0680ed98c091b5a4398c221d2c646f80a417f032f72bf8ba02` |
| `data/processed/preprocessing_manifest.pkl` | `977fefbaadeae996b77134b219d47b8b6a2f3c60443bc9c4ff663c4cfdeeafcf` |
| `models/scaler.pkl` | `572fbad9e93b3615721198dbe36415f49f695fd143a006a3779d082143636172` |

Tailles : 757 437 / 162 308 / 162 309 lignes.

## 2. Aplatissement

- (N, 15, 39) → (N, 585) par `X.reshape(N, 585)` sur le tableau C-contigu : **ordre ligne par ligne** (pas de temps t de 0 à 14, puis feature f dans l'ordre de `feature_names.pkl`) ; colonne `t * 39 + f`.
- Noms : `t{t:02d}__{feature}` (ex. `t00__flow_duration` … `t14__...`).
- Contrôle : `X_plat[:, t * 39 + f] == X[:, t, f]` pour tous t, f (égalité exacte).

## 3. Modèles et réglages

**Mêmes hyperparamètres que NB03** (cellule 8), graine 42. Seule change la pondération de XGBoost et Naive_Bayes, pour donner aux modèles ML l'équilibrage du DL.

| Modèle | Hyperparamètres (NB03) | Pondération dans 03b |
|---|---|---|
| Decision_Tree | `max_depth=30`, `random_state=42` | `class_weight='balanced'` (comme NB03) |
| Naive_Bayes | `GaussianNB()` | `sample_weight = class_weights_normalized[y_train]` |
| KNN | `n_neighbors=5`, `weights='distance'`, `n_jobs=-1` | **aucune** (KNN n'accepte pas de poids d'exemples) |
| Random_Forest | `n_estimators=200`, `max_depth=30`, `random_state=42`, `n_jobs=-1` | `class_weight='balanced_subsample'` (comme NB03) |
| SVM_Linear | `LinearSVC(C=1.0, max_iter=5000, dual=False, random_state=42)` | `class_weight='balanced'` (comme NB03) |
| XGBoost | `n_estimators=200`, `max_depth=10`, `learning_rate=0.1`, `subsample=0.8`, `colsample_bytree=0.8`, `tree_method='hist'`, `eval_metric='mlogloss'`, `random_state=42`, `n_jobs=-1`, `verbosity=0` | `sample_weight = class_weights_normalized[y_train]` |

Remarque : avec `sample_weight`, `GaussianNB` calcule aussi ses probabilités a priori à partir des comptes pondérés ; c'est l'effet attendu de l'équilibrage et il est déclaré tel quel.

**Modèle complémentaire** : `XGBoost_ligne_pondere` = XGBoost **par ligne** (données de NB03, § 1.4), mêmes hyperparamètres, avec `sample_weight = class_weights_normalized[y_train_lignes]` (poids du DL indexés par la classe de chaque ligne). Il isole l'effet de l'équilibrage seul (NB03 XGBoost par ligne non pondéré → par ligne pondéré → par fenêtre pondéré). Il ne participe pas au classement du § 4.

Aucun réglage d'hyperparamètre, aucune relance avec d'autres paramètres. Les avertissements d'entraînement restent visibles ; la non-convergence éventuelle du SVM est rapportée (`Converged`, `N_iter_max`) sans changer son score.

## 4. Protocole d'évaluation

1. Chaque modèle est entraîné **une seule fois** sur TRAIN.
2. Métriques VAL calculées une fois par modèle : Accuracy, F1 macro, F1 pondéré, précision et rappel macro, sur les 34 classes (`labels=np.arange(34)`, `zero_division=0`) — fonctions de NB03, prédiction par lots de 1 024.
3. **Classement sur `Val_F1_macro` uniquement** des 6 modèles sur fenêtres ; égalité départagée par `Val_Accuracy` puis par le nom (règle de NB03). Le « meilleur ML sur fenêtres » est le rang 1.
4. Le classement est **gelé** (fichier `results/metrics/03b_partiel/_classement_val.json`) avant tout chargement de TEST.
5. TEST est ensuite évalué **une seule fois** par modèle (les 6 modèles et le complémentaire). Ces scores sont descriptifs : ils ne changent ni le classement ni le verdict.
6. **Reprise** : après chaque modèle, ses métriques VAL sont écrites dans `results/metrics/03b_partiel/<modele>.json` et le modèle dans `models/ml_fenetres/<modele>.joblib` (dossier ignoré par git). À la relance, un modèle terminé n'est pas réentraîné (paramètres et empreintes des données relus et comparés : une relance avec d'autres réglages est refusée). Les métriques TEST sont écrites dans `03b_partiel/<modele>__test.json` et ne sont jamais recalculées. Un journal `03b_partiel/_journal.jsonl` enregistre chaque début et fin d'entraînement et chaque évaluation TEST ; l'audit final exige exactement 1 entraînement terminé et 1 évaluation TEST par modèle (un entraînement interrompu par une coupure est compté et rapporté à part).

## 5. Référence DL (lue, pas recalculée)

MSCNN-BiLSTM-Attention, graine 42 (`models/main_model.pth`, SHA-256 `2b4e31284edc653af718428856c0a043b68c9677a34f403140f8abe32eba231d`, identique à `mscnn_bilstm_attention_seed42.pth`) :

- F1 macro VAL **0,8564** (valeur exacte 0,856378, `models/04_best_main_config.json :: validation_f1_macro`, égale à `results/metrics/04_multiseed_runs.csv`, graine 42) ;
- F1 macro TEST **0,8245** (valeur exacte 0,824499, `results/metrics/04_main_mscnn_test_metrics.json :: test_metrics.F1_macro`).
- F1 par classe : `classification_report` de `04_main_mscnn_test_metrics.json` (checkpoint vérifié par SHA-256, 23 136 fenêtres TEST). Si ce fichier est absent ou incohérent, le F1 par classe est recalculé **en inférence seule** sur TEST avec `models/main_model.pth` (SHA vérifié), sans réentraînement.

Empreintes des fichiers de référence (vérifiées au début et à la fin de 03b ; ils ne doivent pas changer) :

| Fichier | SHA-256 |
|---|---|
| `results/metrics/03_baselines_ml.csv` | `a065a40701262d63a4d902d6624584cdf75babb58951f546c946b8553745d8fb` |
| `models/04_best_main_config.json` | `756524be0862bb22f61a879a6383b5ab8bb1bd4f6b0adc252626e6f1d21e70d0` |
| `results/metrics/04_main_mscnn_test_metrics.json` | `eabaae6ed80abe7494f23644d73986a248f8f4f89f75bcc4164e509800c30a63` |
| `results/metrics/04_multiseed_runs.csv` | `fd377b0dd55605ca4916b74c8fae437cf1f3c89985dee3c9dac2bbda0e3221f4` |
| `results/metrics/04_tableau_global.csv` | `65217c71f640b02d724dc073b8b56cc77407b674322572d9e0b5f14a4c690595` |

En plus, tous les fichiers `results/metrics/03_*`, `results/metrics/04_*`, `results/figures/03_*`, `results/figures/04_*`, `models/04_*.json` et `models/main_model.pth` sont empreintés au début et à la fin de 03b et de 03r : aucun ne doit changer.

## 6. Règle de lecture (fixée à l'avance, descriptive)

Soit F1_ML = `Val_F1_macro` du meilleur ML sur fenêtres (§ 4.3) et F1_DL = 0,856378 (§ 5). Seuil = F1_DL − 0,01 = **0,846378**.

- si F1_ML ≥ 0,846378 : « **à égalité ou mieux à unité égale** » (écart F1_DL − F1_ML rapporté, éventuellement négatif) ;
- sinon : « **le DL reste devant à unité égale, écart = F1_DL − F1_ML** ».

Les F1 TEST sont rapportés à côté, sans changer le verdict.

**Dans tous les cas, le modèle du système reste MSCNN-BiLSTM-Attention.** Justification écrite avant de voir les résultats : le système repose sur l'apprentissage fédéré (FedAvg / FedProx, NB05), la confidentialité différentielle (DP-SGD, NB06) et les défenses byzantines sur les poids (NB07 v2), qui supposent un modèle **différentiable** dont on agrège des mises à jour de paramètres ; les arbres (Decision_Tree, Random_Forest, XGBoost), KNN et Naive_Bayes ne s'insèrent pas dans cette chaîne sans changer de protocole. Ce protocole mesure le coût ou le gain de performance de ce choix à unité égale ; il ne le remet pas en cause.

## 7. Étape 1 — Réexécution de contrôle de NB03 dans la v2 (03r)

Les sorties affichées de `03_baselines_ml.ipynb` montrent des chemins de l'ancien emplacement du projet : la dernière exécution a eu lieu hors v2. `notebooks/03r_controle_baselines_ml_v2.ipynb` est une copie de NB03 dont le **code de calcul est identique**. Différences, toutes déclarées dans la première cellule :

1. emplacement des sorties : modèles dans `models/ml_controle_v2/` (ignoré par git), résultats dans `results/metrics/03r_controle_baselines_ml_v2.csv`, figure dans `results/figures/03r_controle_ml_f1.png` ;
2. noyau `env_v2` (NB03 déclare `env_pfe`, ancien environnement) ;
3. une cellule Markdown d'en-tête, une cellule d'empreintes des fichiers protégés (§ 5) juste après la configuration, et deux cellules finales : contrôle de ces empreintes et **comparaison automatique** avec `results/metrics/03_baselines_ml.csv` : même ordre de classement ? écarts de F1 VAL et TEST (et d'accuracy) par modèle, tolérance d'affichage 1e-6 → `results/metrics/03r_comparaison_nb03.csv`, verdict « identique » ou liste des écarts. Aucun écart n'est corrigé : il est rapporté. Les temps d'exécution diffèrent normalement et ne comptent pas comme écarts.

## 8. Sorties de 03b

- `results/metrics/03b_baselines_ml_fenetres.csv` : 6 modèles sur fenêtres + complémentaire ; toutes les métriques VAL et TEST, pondération, temps d'entraînement et d'inférence, convergence, avertissements, SHA-256 du modèle.
- `results/metrics/03b_ligne_vs_fenetre.csv` : pour chaque modèle, F1 VAL et TEST par ligne (NB03, `03_baselines_ml.csv`) et par fenêtre (03b), avec la source et la pondération de chaque côté et les écarts ; ligne du complémentaire (côté ligne) ; référence DL (côté fenêtre). Si `03r_controle_baselines_ml_v2.csv` existe, ses F1 sont ajoutés en colonnes supplémentaires.
- `results/metrics/03b_f1_par_classe.csv` : F1 TEST par classe (34 classes, support) du meilleur ML sur fenêtres et du DL de référence (§ 5).
- `results/figures/03b_ligne_vs_fenetre.png` : barres appariées ligne / fenêtre par modèle (VAL et TEST), barre supplémentaire du complémentaire pour XGBoost, ligne horizontale pour le DL.
- `results/metrics/03b_verdict.json` : application du § 6 avec les chiffres.
- `results/metrics/03b_partiel/` : reprise et journal (petits fichiers JSON, conservés comme trace).

Les unités d'évaluation diffèrent entre NB03 (162 309 lignes TEST) et 03b (23 136 fenêtres TEST) : la comparaison ligne / fenêtre est **descriptive**. La comparaison ML fenêtre / DL est à unité égale (mêmes fenêtres TRAIN, VAL et TEST, mêmes poids).

## 9. Audit final de 03b (assertions)

Empreintes des entrées conformes au § 1 ; fichiers protégés inchangés (§ 5, début / fin) ; exactement 1 entraînement terminé et 1 évaluation TEST par modèle (journal) ; classement gelé avant le premier TEST ; 6 modèles classés ; verdict conforme au § 6 recalculé à partir du CSV.

## 10. Mode essai

Variable d'environnement `FIX10_ESSAI=1` : 2 000 fenêtres TRAIN, 500 VAL, 500 TEST (tirage avec graine 42, au moins une fenêtre par classe), Decision_Tree et Naive_Bayes seulement, complémentaire sur 2 000 / 500 / 500 lignes ; sorties dans `.tmp_tests/fix10_essai/` uniquement (jamais dans `results/` ni `models/`). Sert à vérifier l'enchaînement et la reprise ; ses chiffres ne sont pas des résultats.

## Écarts au protocole

*(aucun à la rédaction)*
