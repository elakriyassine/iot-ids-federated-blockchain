# Résultats XAI-1000 — robustesse de l'explicabilité (complément de NB08a v2)

{{q.mode}}Document généré par `notebooks/08f_xai_1000.ipynb` (`docs/resultats_xai1000.py`) le {{s.date}} : chaque chiffre est lu dans un fichier de `results/xai_1000/` ou de NB08a v2. **NB08a v2 et ses sorties `08v2_*` restent les résultats principaux** ; ce complément rapporte des contrôles de robustesse tels qu'ils sortent, y compris lorsqu'ils sont moins favorables.

## 1. Protocole

- Protocole écrit et commité avant l'exécution : [docs/PROTOCOLE_XAI1000.md](PROTOCOLE_XAI1000.md).
- Modèle de démonstration `{{s.modele.fichier}}` (SHA-256 `{{s.modele.sha256_court}}…`), fenêtres de {{s.data.T}} pas × {{s.data.D}} features, {{s.data.C}} classes.
- Échantillon commun : {{s.echantillon.n}} fenêtres TEST (`stratified_sample`, graine {{s.echantillon.graine}}), identiques aux fenêtres PFI de NB08a v2. Elles servent à SHAP, PFI, ECS, fidélité globale et attention. {{s.echantillon.recouvrement_shap300}} d'entre elles figurent aussi parmi les {{s.echantillon.n_shap_08v2}} fenêtres SHAP de NB08a v2 (graine {{s.echantillon.graine_shap_08v2}}).
- Effectifs par classe : de {{s.echantillon.n_min}} à {{s.echantillon.n_max}} fenêtres ; {{s.echantillon.n_classes_inf_seuil}} classes ont moins de {{s.seuils.n_min_classe}} fenêtres ({{s.echantillon.classes_inf_seuil}}) : leurs résultats par classe sont peu fiables.
- Versions : shap {{s.versions.shap}}, torch {{s.versions.torch}}, scipy {{s.versions.scipy}}, numpy {{s.versions.numpy}}.

## 2. Reproductibilité

{{s.reproductibilite.n_pass}} contrôles PASS sur {{s.reproductibilite.n_total}}, effectués avant tout nouveau calcul :

{{t.repro}}

## 3. SHAP

- KernelExplainer, protocole de `src_fl/xai.py` inchangé : moyenne temporelle de chaque fenêtre, séquence reconstruite par répétition constante, sortie softmax ; fond de {{s.shap.fond}} fenêtres VAL (graine {{s.shap.graine_fond}}), `nsamples` = {{s.shap.nsamples}}.
- {{s.shap.n}} fenêtres expliquées en {{s.shap.n_lots}} lots de {{s.shap.taille_lot}} ; graine du lot = {{s.shap.graine_lot_0}} + numéro du lot. Durée de calcul : {{s.shap.duree_s}} ({{s.shap.duree_par_fenetre_s}} par fenêtre).
- `l1_reg` lu sur l'explainer après le calcul : `{{s.shap.l1_reg}}` ; fraction des coalitions évaluées : {{s.shap.fraction_evaluee}} ({{s.shap.M}} features variables) ; régularisation appliquée : {{s.shap.selection}}.
- Part des valeurs SHAP exactement nulles (effet de la sélection) : {{s.shap.part_zeros}}.
- Top-10 SHAP : {{s.shap.top10}}.

## 4. PFI

- Permutation de chaque feature entre fenêtres (sur tous les pas), {{s.pfi.repetitions}} répétitions, graine {{s.pfi.graine}}, sur les {{s.pfi.n}} fenêtres communes. F1 macro de référence : {{s.pfi.f1_reference}}. Durée : {{s.pfi.duree_s}}.
- Top-10 PFI : {{s.pfi.top10}}.

Classements complets (importance SHAP = |SHAP| moyen sur les classes et les fenêtres ; PFI = baisse moyenne du F1 macro) :

{{t.classements}}

## 5. ECS

- **ECS_same_1000** (Spearman SHAP / PFI sur les mêmes fenêtres) : {{s.ecs.same_1000}} (p = {{s.ecs.p}}).
- Kendall τ : {{s.ecs.kendall}} (p = {{s.ecs.p_kendall}}). Avec les importances PFI arrondies comme dans NB08a v2 : {{s.ecs.same_1000_pfi_arrondie}}.
- ECS de NB08a v2 (SHAP et PFI sur des fenêtres différentes) : {{s.ecs.nb08a_v2}} (p = {{s.ecs.p_nb08a_v2}}).
- Top-10 : {{s.ecs.top10_communes}} features communes sur {{s.ecs.k10}} ; seulement SHAP : {{s.ecs.top10_shap_seul}} ; seulement PFI : {{s.ecs.top10_pfi_seul}}.
- Top-20 : {{s.ecs.top20_communes}} features communes sur {{s.ecs.k20}} ; seulement SHAP : {{s.ecs.top20_shap_seul}} ; seulement PFI : {{s.ecs.top20_pfi_seul}}.
- Stabilité de SHAP lui-même (importances sur les fenêtres de NB08a v2 contre l'échantillon commun) : Spearman {{s.ecs.stabilite_shap_300_1000}} (p = {{s.ecs.p_stabilite}}) ; Top-10 communs : {{s.ecs.top10_communes_shap_300_1000}} sur {{s.ecs.k10}} (seulement NB08a v2 : {{s.ecs.top10_shap300_seul}} ; seulement XAI-1000 : {{s.ecs.top10_shap1000_seul}}).
- Figure : [xai_1000_rangs_shap_pfi.png](../results/xai_1000/xai_1000_rangs_shap_pfi.png).

## 6. IC95 et stabilité des Top-K

- Bootstrap apparié sur les fenêtres : B = {{s.bootstrap.B}}, graine {{s.bootstrap.graine}} ; mêmes indices pour SHAP et PFI ; PFI conditionnelle aux permutations d'origine. Durée : {{s.bootstrap.duree_s}}.
- IC à {{s.bootstrap.niveau_pct}} % de l'ECS_same_1000 : percentile {{s.bootstrap.ic_percentile}} ; BCa {{s.bootstrap.ic_bca}} ({{s.bootstrap.bca_statut}}). Réplications sans valeur : {{s.bootstrap.n_nan}}.
- L'ECS de NB08a v2 {{q.ecs_dans_ic}} l'IC percentile.
- Features présentes dans le Top-10 dans au moins {{s.seuils.freq_topk}} des réplications : {{s.bootstrap.n_top10_freq_sup_shap}} pour SHAP, {{s.bootstrap.n_top10_freq_sup_pfi}} pour PFI.
- Figure : [xai_1000_ecs_bootstrap.png](../results/xai_1000/xai_1000_ecs_bootstrap.png).

Fréquence d'appartenance au Top-K sur les réplications (features apparaissant au moins une fois dans un Top-20) :

{{t.topk}}

## 7. Groupes

Groupes corrigés : chaque classe dans exactement un groupe ; `DDOS-SLOWLORIS` est dans {{s.groupes.slowloris}} seulement.

{{t.groupes_def}}

ECS_groupe = |SHAP| moyen des classes du groupe contre PFI **globale** (définition de NB08a v2), triée du meilleur au moins bon. Les deux dernières colonnes séparent l'effet des groupes (fenêtres de NB08a v2, groupes corrigés) de celui de l'échantillon.

{{t.groupes}}

## 8. Attention

- {{s.attention.n}} fenêtres ; pas de poids moyen maximal toutes classes confondues : T{{s.attention.pas_max_global}} ({{s.attention.poids_max_global}}).
- Entropie normalisée des profils de classe (entropie ÷ {{s.attention.log2_T}} bits) : moyenne {{s.attention.entropie_normalisee_moyenne}}, de {{s.attention.entropie_normalisee_min}} ({{s.attention.classe_entropie_min}}) à {{s.attention.entropie_normalisee_max}}. Classes au profil proche de l'uniforme (entropie normalisée ≥ {{s.seuils.entropie}}) : {{s.attention.n_classes_uniforme}} sur {{s.data.C}}.
- Figure corrigée (carte et entropies sur le même axe) : [xai_1000_attention.png](../results/xai_1000/xai_1000_attention.png). Astérisque : moins de {{s.seuils.n_min_classe}} fenêtres.

{{t.attention}}

**Bonus exploratoire (attribution par pas de temps, GradientExplainer)** : {{s.gradient.statut}}.
<!--si:s.gradient.spearman-->Sur les {{s.gradient.n}} premières fenêtres de l'échantillon commun (`nsamples` = {{s.gradient.nsamples}}, graine {{s.gradient.graine}}, durée {{s.gradient.duree_s}}) : Spearman entre l'importance par feature et KernelSHAP = {{s.gradient.spearman_features}} (p = {{s.gradient.p_features}}) ; Spearman entre le profil temporel et l'attention moyenne = {{s.gradient.spearman_temporel}} (p = {{s.gradient.p_temporel}}) ; pas maximal T{{s.gradient.pas_max_gradient}} (gradient) et T{{s.gradient.pas_max_attention}} (attention). Top-5 par gradient : {{s.gradient.top5}}. Résultat exploratoire, sans conclusion principale.<!--sinon-->Aucun résultat : voir le statut ci-dessus.<!--fin-->

## 9. Fidélité globale

K features masquées par la constante du fond SHAP, contre K features aléatoires ({{s.fidelite_globale.n_alea}} tirages, graine {{s.fidelite_globale.graine}}, identiques pour les deux classements). Ratio = SHAP_drop / Random_drop. Ratio supérieur à un : {{s.fidelite_globale.n_ratio_sup_1_08v2}} valeurs de K sur {{s.fidelite_globale.n_k}} avec le classement de NB08a v2, {{s.fidelite_globale.n_ratio_sup_1_1000}} sur {{s.fidelite_globale.n_k}} avec celui de XAI-1000. Figure : [xai_1000_fidelite_globale.png](../results/xai_1000/xai_1000_fidelite_globale.png).

{{t.fid_globale}}

## 10. Fidélité locale

(i) Les {{s.fidelite_locale.n_alertes_08v2}} alertes de NB08a v2, relues sans recalcul. (ii) Les {{s.fidelite_locale.n_attaque}} fenêtres expliquées prédites comme attaque ({{s.fidelite_locale.n_bien}} bien classées, {{s.fidelite_locale.n_mal}} mal classées ; {{s.fidelite_locale.n_benigne_predite}} prédites BENIGN, hors champ) : top-k SHAP de la classe prédite remplacées par la valeur de fond, contre k features aléatoires ({{s.fidelite_locale.n_alea}} tirages, graine {{s.fidelite_locale.graine}}). « SHAP > hasard » : baisse top-k supérieure à la baisse aléatoire moyenne ; IC95 de Wilson. Durée : {{s.fidelite_locale.duree_s}}.

{{t.fid_locale}}

## 11. Exemples

Alertes de NB08a v2 (valeurs relues) : correcte de plus haut score, correcte de plus faible score, et les {{s.exemples.n_erreurs}} erreurs du modèle ({{s.exemples.n}} exemples, aucun cas incorrect retiré).

{{t.exemples}}

## 12. Comparaison avec NB08a v2

{{t.comparaison}}

## 13. Réponses aux questions de conclusion

Règles de lecture fixées dans le protocole avant l'exécution.

1. **Cohérence SHAP / PFI** : sur les mêmes fenêtres, ECS = {{s.ecs.same_1000}}, IC95 percentile {{s.bootstrap.ic_percentile}}, BCa {{s.bootstrap.ic_bca}} ; l'ECS de NB08a v2 ({{s.ecs.nb08a_v2}}) {{q.ecs_dans_ic}} cet intervalle.
2. **Stabilité sur les mêmes fenêtres** : Spearman SHAP NB08a v2 / XAI-1000 = {{s.ecs.stabilite_shap_300_1000}}, Top-10 communs {{s.ecs.top10_communes_shap_300_1000}} sur {{s.ecs.k10}} ; features dans le Top-10 d'au moins {{s.seuils.freq_topk}} des réplications : {{s.bootstrap.n_top10_freq_sup_shap}} (SHAP), {{s.bootstrap.n_top10_freq_sup_pfi}} (PFI).
3. **Significativité** : p = {{s.ecs.p}} (seuil {{s.seuils.p}}) et IC95 percentile {{s.bootstrap.ic_percentile}} : concordance {{q.significatif}}.
4. **Top-K contre hasard** : ratio supérieur à un pour {{s.fidelite_globale.n_ratio_sup_1_1000}} valeurs de K sur {{s.fidelite_globale.n_k}} (classement XAI-1000) et {{s.fidelite_globale.n_ratio_sup_1_08v2}} sur {{s.fidelite_globale.n_k}} (classement NB08a v2).
5. **Fidélité locale** : sur les {{s.fidelite_locale.n_attaque}} fenêtres prédites attaque, la borne basse de Wilson dépasse {{s.seuils.wilson}} pour {{s.fidelite_locale.n_k_wilson_sup}} valeurs de k sur {{s.fidelite_locale.n_k}}.
6. **Apport temporel de l'attention** : {{s.attention.n_classes_uniforme}} profils de classe sur {{s.data.C}} sont proches de l'uniforme (entropie normalisée moyenne {{s.attention.entropie_normalisee_moyenne}}) ; bonus GradientExplainer (exploratoire) : {{s.gradient.statut}}<!--si:s.gradient.spearman-->, Spearman profil temporel / attention = {{s.gradient.spearman_temporel}}<!--sinon--><!--fin-->.
7. **Reproductibilité** : {{s.reproductibilite.n_pass}} contrôles de reproductibilité PASS sur {{s.reproductibilite.n_total}} ; audit complet : {{s.audit.n_pass}} PASS sur {{s.audit.n_total}} contrôles (`results/xai_1000/xai_1000_audit.txt`).

## 14. Perspectives

- KernelSHAP porte sur la moyenne temporelle des fenêtres ; l'attribution par pas de temps et par feature n'est explorée ici que par GradientExplainer, sur un sous-échantillon, à titre exploratoire.
- La sélection AIC de `l1_reg="auto"` met à zéro une partie des valeurs SHAP ; une comparaison avec `l1_reg=False` (sans sélection) demanderait un nouveau calcul SHAP complet.
- Le bootstrap est conditionnel aux permutations de la PFI ; tirer de nouvelles permutations à chaque réplication demanderait de nouvelles prédictions du modèle.
- Les classes de moins de {{s.seuils.n_min_classe}} fenêtres limitent les conclusions par classe (attention, groupes Injection et Other).
