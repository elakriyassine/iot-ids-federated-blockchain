# Protocole XAI-1000 — robustesse de l'explicabilité (complément de NB08a v2)

*Rédigé le 15/10/2026, avant tout calcul XAI-1000 ; à commiter avant l'exécution de `notebooks/08f_xai_1000.ipynb`. Les choix ci-dessous ne sont pas modifiés après exécution. Tout écart constaté à l'exécution est ajouté à la fin (« Écarts au protocole »), avec sa date.*

## 0. Statut

- NB08a v2 (`notebooks/08a_shap_attention_v2.ipynb`) et ses sorties `results/metrics/08v2_*`, `results/figures/08v2_*` restent les **résultats principaux**. Ils sont en lecture seule : ni modifiés, ni écrasés, ni recalculés à leur place. Leur empreinte SHA-256 est relevée au début et à la fin du notebook.
- XAI-1000 ajoute des **contrôles de robustesse**. Il ne cherche pas à améliorer les métriques. Tous les résultats sont rapportés tels qu'ils sortent, y compris s'ils sont moins bons que ceux de NB08a v2.
- Code : `src_fl/xai_1000.py` (fonctions, paramètres) et `notebooks/08f_xai_1000.ipynb` (exécution). Le protocole d'explication de `src_fl/xai.py` n'est pas modifié.
- Sorties : `results/xai_1000/` ; document `docs/RESULTATS_XAI1000.md`, généré par le notebook à partir de ces fichiers (`docs/resultats_xai1000.py`) et vérifié par `docs/verifier_chiffres.py`.
- Mode essai (variable d'environnement `XAI1000_ESSAI=1`) : 5 fenêtres SHAP, B = 50, sorties dans `.tmp_tests/xai_1000_essai/` (jamais dans `results/xai_1000/` ni `docs/`).

Points de NB08a v2 traités : (a) SHAP et PFI sur des fenêtres différentes ; (b) pas d'IC sur l'ECS ; (c) `DDOS-SLOWLORIS` dans deux groupes ; (d) figure d'entropie inversée par rapport à la carte, entropies non imprimées ; (e) pas de colonne « ratio » en fidélité globale ; (f) fidélité locale sur 30 alertes seulement ; (g) sélection AIC de KernelSHAP non écrite.

## 1. Échantillon commun

- `idx = xai.stratified_sample(X_test, y_test, 1000, seed=44)` : **exactement l'échantillon PFI de NB08a v2** (`SEED + 2`). Il n'est pas tiré à nouveau autrement.
- Ces 1 000 fenêtres servent à SHAP, PFI, ECS, fidélité globale et attention ; la fidélité locale porte sur celles qui sont prédites comme attaque ; le bonus du § 11 sur les 300 premières (ordre de `idx`).
- Contrôles : 1 000 indices uniques ; forme `(1000, 15, 39)` ; aucun NaN ni inf ; même tableau d'indices passé à chaque calcul (empreinte SHA-256 des indices relue avant chaque partie).
- Sorties : `xai_1000_indices.npy`, `xai_1000_class_counts.csv`. Le nombre de fenêtres communes avec les 300 fenêtres SHAP de NB08a v2 est rapporté.

## 2. Contrôles de reproductibilité (avant tout nouveau calcul)

Le notebook s'arrête si l'un d'eux échoue.

1. **PFI** recalculée sur les 1 000 fenêtres avec le code de NB08a v2 (cellule 12) : `RandomState(42)`, 5 répétitions, prédiction par lots de 128, F1 macro (`zero_division=0`). Les 39 moyennes et écarts-types, arrondis à 6 décimales comme dans NB08a v2, sont égaux à `08v2_pfi_results.csv` (tolérance 1e-6). Le F1 de référence arrondi à 4 décimales est égal à `08v2_shap_config.json :: pfi.f1_reference`.
2. **Fidélité globale avec le classement SHAP de NB08a v2** (`08v2_artefacts.npz :: feature_importance_shap`), code de NB08a v2 (cellule 16), graine 142 : tableau égal à `08v2_fidelity_check.csv`.
3. **Fond SHAP** : `ctx.fond_seq` égal à `X_val[stratified_sample(X_val, y_val, 100, seed=43)]`.
4. **Déterminisme SHAP** : les 3 premières fenêtres de l'échantillon, expliquées deux fois avec `np.random.seed(42)`, donnent des valeurs identiques (égalité exacte).
5. **ECS de NB08a v2** recalculée à partir de `08v2_artefacts.npz` (importances SHAP et PFI arrondies, telles que stockées) : égale à `08v2_shap_config.json :: spearman_shap_pfi.global` à 4 décimales.

## 3. SHAP sur les 1 000 fenêtres communes

- Protocole de `src_fl/xai.py` inchangé : `KernelExplainer` ; moyenne temporelle (15, 39) → (39,) ; wrapper par répétition constante sur 15 pas ; softmax 34 classes ; fond = 100 fenêtres VAL (graine 43) ; `nsamples = 500`.
- `l1_reg` : non passé par `xai.py`, donc **défaut de shap 0.43.0, `"auto"`**. Comme `nsamples / 2^30 < 0,2` (39 features variables), `"auto"` applique une **sélection de features par AIC** (`LassoLarsIC(criterion="aic")`) avant l'estimation, pour chaque classe : des valeurs SHAP exactement nulles en résultent. La valeur réellement lue sur l'explainer après le calcul (`l1_reg`, `nsamples`, `max_samples`, nombre de features variables) est écrite dans `xai_1000_config.json` ; la part de valeurs exactement nulles est rapportée.
- **Lots et graines** : 20 lots de 50 fenêtres dans l'ordre de `idx`. Avant le lot b (b = 0 … 19) : `np.random.seed(42 + b)`. Le résultat ne dépend donc pas des interruptions. Le lot 0 utilise la graine 42 comme NB08a v2. Contrôle : les 3 premières lignes du lot 0 sont égales aux valeurs du contrôle de déterminisme (§ 2.4).
- **Reprise** : chaque lot est écrit dans `results/xai_1000/partiel/lot_XXX.npz` dès qu'il est calculé (écriture atomique) ; une relance reprend au premier lot absent. Les paramètres (indices, fond, `nsamples`, graines, taille de lot) sont écrits dans `partiel/parametres.json` ; une relance avec d'autres paramètres est refusée. Assert final : 1 000 fenêtres, sans trou ni doublon, dans l'ordre de `idx`.
- **Importance globale** : |SHAP| moyen sur les 34 classes et les 1 000 fenêtres (définition de NB08a v2).
- Sorties : `xai_1000_shap.npz` (valeurs (34, 1000, 39), valeur de référence (34,), indices, paramètres), `xai_1000_shap_ranking.csv` (39 features, importance, rang), durée, part des valeurs nulles.

## 4. PFI et ECS sur les mêmes fenêtres

- PFI : celle du § 2.1 (mêmes fenêtres). Classement complet : `xai_1000_pfi.csv`. Les prédictions de chaque fenêtre (référence, et chaque couple feature × répétition : 39 × 5 vecteurs de 1 000) sont stockées dans `xai_1000_pfi_predictions.npz` pour le bootstrap.
- **ECS_same_1000** = Spearman entre les 39 importances SHAP (1 000) et PFI (1 000), valeurs non arrondies. La valeur obtenue avec les importances PFI arrondies à 6 décimales (comme NB08a v2) est aussi rapportée.
- Rapportés aussi : p-value, Kendall τ (secondaire), recouvrement des Top-10 et Top-20 (features communes, seulement SHAP, seulement PFI). Classements par importance décroissante, tri stable (égalité : plus petit indice de feature d'abord).
- Figure : rang SHAP contre rang PFI, avec la diagonale.
- Comparaison avec NB08a v2 : ECS 300 / 1 000 contre ECS_same_1000 ; Spearman entre importances SHAP sur 300 fenêtres (NB08a v2) et sur 1 000 fenêtres (stabilité de SHAP lui-même), et recouvrement de leurs Top-10.

## 5. Intervalle de confiance de l'ECS (bootstrap apparié sur les fenêtres)

- Unité rééchantillonnée : **les 1 000 fenêtres**, avec remise, **B = 2 000**, `np.random.default_rng(42)`. Le même tirage d'indices sert à SHAP et à PFI dans chaque réplication (apparié). Les 39 features ne sont jamais rééchantillonnées.
- SHAP : importance recalculée à partir des valeurs SHAP stockées par fenêtre (aucun nouveau calcul SHAP).
- PFI : F1 macro recalculés sur les indices tirés à partir des prédictions stockées (§ 4), pour la référence et chaque (feature, répétition) ; importance = F1 de référence − moyenne des 5 F1 permutés. **Bootstrap conditionnel aux permutations** : les permutations restent celles de l'échantillon d'origine. Le F1 macro pondéré par les comptes de tirage suit la définition de scikit-learn (classes présentes dans y ou dans la prédiction de la réplication) ; contrôle : égal à `f1_score` sur l'échantillon d'origine (tolérance 1e-12).
- **IC95 par percentiles** (2,5 % et 97,5 % des B réplications). **IC95 BCa** par `scipy.stats.bootstrap(method="BCa", n_resamples=2000, rng=np.random.default_rng(42))` sur la même statistique ; scipy tire ses propres réplications (et un jackknife) : ces tirages diffèrent de ceux de l'IC percentile. Si le BCa n'est pas calculable, on l'écrit.
- Fréquence d'appartenance au Top-10 et au Top-20 de chaque feature, pour SHAP et pour PFI, sur les B réplications.
- Sorties : `xai_1000_ecs_bootstrap.csv` (une ligne par réplication), `xai_1000_topk_frequences.csv`, `xai_1000_ecs.json` (ECS, p, IC95 bas et haut, B, graine).

## 6. Groupes d'attaques corrigés

Table explicite `classe → groupe` (`xai_1000_groups.csv`), 34 classes, chacune dans exactement un groupe :

- **BENIGN** : BENIGN ;
- **DDoS** : les 12 classes `DDOS-*`, **dont `DDOS-SLOWLORIS`** (famille DDoS de CICIoT2023, Neto et al. 2023) ;
- **DoS** : les 4 classes `DOS-*` ;
- **Mirai** : les 3 classes `MIRAI-*` ;
- **Recon** : les 4 classes `RECON-*` ;
- **Injection** : SQLINJECTION, COMMANDINJECTION, XSS, BROWSERHIJACKING, BACKDOOR_MALWARE (liste de NB08a v2) ;
- **Other** : DNS_SPOOFING, MITM-ARPSPOOFING, VULNERABILITYSCAN, DICTIONARYBRUTEFORCE, UPLOADING_ATTACK (liste de NB08a v2, **sans `DDOS-SLOWLORIS`**).

ECS par groupe : **même définition que NB08a v2** (|SHAP| moyen des classes du groupe contre PFI **globale**), nommée « ECS_groupe (SHAP groupe / PFI globale) ». IC95 par le même bootstrap. Tableau trié du meilleur au moins bon, à côté des valeurs de NB08a v2 (300 fenêtres, anciens groupes) et de la valeur sur les 300 fenêtres de NB08a v2 avec les groupes corrigés (calculée à partir de `08v2_artefacts.npz`, pour séparer l'effet des groupes de celui de l'échantillon).

## 7. Attention (1 000 fenêtres communes)

- Poids de `xai.ContexteXAI.attention` (softmax sur 15 pas). Contrôle : somme des 15 poids = 1 (± 1e-5) pour chaque fenêtre.
- Par classe (`xai_1000_attention_entropy.csv`) : n fenêtres ; entropie (base 2) du profil moyen (définition de NB08a v2, `+1e-10`) ; entropie normalisée (÷ log2 15) ; entropie moyenne par fenêtre ; pas de poids moyen maximal et sa valeur.
- Figure corrigée : carte de chaleur et barres d'entropie **sur le même axe y** (une ligne = une classe, même ordre, étiquettes « classe (n) ») ; classes avec n < 5 marquées d'un astérisque, expliqué dans la légende. Contrôle : ordre des classes identique entre noms, valeurs et barres.
- Critère de lecture fixé à l'avance : un profil de classe est dit « proche de l'uniforme » si son entropie normalisée est ≥ 0,95.

## 8. Fidélité globale

- K = 5, 10, 15, 20 ; masquage des K features par la constante `X_bg_seq.mean(axis=(0, 1))` (fond SHAP) ; 5 tirages aléatoires de K features, `RandomState(142)` ; baisse du F1 macro sur les 1 000 fenêtres ; **ratio = SHAP_drop / Random_drop** (valeurs non arrondies).
- Deux versions : (i) classement SHAP de NB08a v2 (contrôle, identique à `08v2_fidelity_check.csv`) ; (ii) classement SHAP sur 1 000 fenêtres (nouveau). Même graine 142 dans les deux : les tirages aléatoires sont identiques.
- Sortie : `xai_1000_fidelity_global.csv`.

## 9. Fidélité locale étendue

- (i) Les 30 alertes de NB08a v2 : relues dans `08v2_fidelite_xai.csv` (aucun recalcul).
- (ii) **Toutes les fenêtres de l'échantillon prédites comme attaque** (prédiction = argmax de `ctx.proba`, classe ≠ BENIGN) : `xai.fidelite_instance`, φ = valeurs SHAP de la classe prédite (§ 3), k = 1, 3, 5, 10, 5 tirages aléatoires, graine 42.
- Par k : baisse moyenne top-k et hasard, ratio des moyennes, nombre et part des fenêtres où la baisse top-k dépasse la baisse aléatoire moyenne, **IC95 de Wilson** ; pour toutes les fenêtres, puis séparément pour les bien classées et les mal classées.
- Critère de lecture fixé à l'avance : SHAP « fait mieux que le hasard » pour un k si la borne basse de Wilson dépasse 0,5.
- Sorties : `xai_1000_fidelity_local.csv` (résumé), `xai_1000_fidelity_local_detail.csv` (une ligne par fenêtre et par k).

## 10. Exemples d'alertes

Lus dans `08v2_explications_alertes.json` (30 alertes de NB08a v2), règles fixées maintenant :
- correcte très confiante : alerte correcte de plus haut score (égalité : plus petit numéro d'alerte) ;
- correcte peu confiante : alerte correcte de plus faible score ;
- erreurs du modèle : **toutes** les alertes incorrectes (aucune n'est retirée).

Pour chacune : classe réelle et prédite, score, top 5 SHAP (valeur exacte et signe), pas d'attention maximal et sa valeur. Sortie : `xai_1000_exemples.json`.

## 11. Bonus exploratoire : attribution par pas de temps

**Déclaré exploratoire** : il ne sert à aucune conclusion principale.
- `shap.GradientExplainer` (PyTorch) sur les vraies fenêtres (15 × 39) des **300 premières fenêtres de l'échantillon commun** ; fond = les 100 fenêtres VAL de `ctx.fond_seq` ; `nsamples = 200`, `rseed = 42` ; sortie = softmax 34 classes, par un module enveloppe (`softmax(modele(x))`) : **le modèle n'est pas modifié** (empreinte de ses poids contrôlée avant et après, mode eval).
- Importance par feature = somme des |φ| sur les 15 pas, moyenne sur classes et fenêtres → Spearman avec l'importance KernelSHAP 1 000.
- Profil temporel = somme des |φ| sur les 39 features, moyenne sur classes et fenêtres → Spearman (15 pas) avec l'attention moyenne des mêmes 300 fenêtres.
- Si l'explainer ne fonctionne pas avec le BiLSTM sans modifier le modèle, on l'écrit et on s'arrête là.
- Sortie : `xai_1000_gradient.npz`, `xai_1000_gradient.json`.

## 12. Contrôles automatiques

`xai_1000_audit.txt`, une ligne PASS / FAIL par contrôle (le notebook s'arrête au premier FAIL, après l'avoir écrit) : formes ; 1 000 fenêtres communes ; 39 features ; 34 classes ; NaN et inf ; mêmes indices ; somme de l'attention ; 39 features par classement ; unicité des groupes ; reproductibilité (§ 2) ; présence de toutes les sorties ; empreintes `08v2_*` inchangées avant et après.

## 13. Lecture des résultats (critères fixés à l'avance)

Les réponses aux 7 questions de `docs/RESULTATS_XAI1000.md` sont calculées à partir des fichiers avec ces règles :
1. cohérence SHAP / PFI : ECS_same_1000, IC95 percentile et BCa ; on indique si l'ECS de NB08a v2 est dans l'IC95 percentile ;
2. stabilité : Spearman SHAP 300 / SHAP 1 000, recouvrement des Top-10, nombre de features présentes dans le Top-10 dans au moins 90 % des réplications (SHAP et PFI) ;
3. significativité : p < 0,05 et borne basse de l'IC95 percentile > 0 ;
4. Top-K contre hasard : nombre de K pour lesquels ratio > 1, pour chaque classement ;
5. fidélité locale : nombre de k pour lesquels la borne basse de Wilson > 0,5 (toutes les fenêtres prédites attaque) ;
6. apport temporel de l'attention : nombre de classes au profil proche de l'uniforme (§ 7) ; Spearman du bonus (exploratoire) ;
7. reproductibilité : nombre de contrôles du § 2 PASS sur le total.

## Écarts au protocole

Aucun à la rédaction (15/10/2026).
