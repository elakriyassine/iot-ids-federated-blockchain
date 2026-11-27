# Protocole — un seul modèle pour la détection, l'explication (XAI) et le rapport LLM

*Rédigé le 09/10/2026, avant tout calcul ; à commiter avant le premier notebook. Les règles ci-dessous ne sont pas modifiées après exécution ; toute décision changée est déclarée dans la section « Écarts au protocole » du notebook concerné.*

## 1. Modèle de démonstration

**Candidats** (même classe `src_fl/modele.py`, 229 603 paramètres, chargement `strict=True`), dans cet ordre :

1. `models/main_model.pth` : modèle centralisé de référence (NB04) ;
2. `models/05_final_fl_model.pth` : modèle fédéré final de NB05 ;
3. `docker/output/run_1att_bruit_gaussien_r1/aggregateur/modele_final.safetensors` ;
4. `docker/output/run_2att_collusion_r1/aggregateur/modele_final.safetensors` ;
5. `docker/output/run_1att_sign_flip_r1/aggregateur/modele_final.safetensors` (modèles globaux finaux des runs Docker v2).

**Mesure** : F1 macro sur la VAL commune (`data/processed/X_val.pkl`, 34 classes, `simulation.metriques`, comme NB07 v2 et le runtime v2) ; F1 macro TEST calculé pour information.

**Règle** : le modèle retenu est celui de **plus haut F1 macro VAL**. En cas d'égalité exacte, le premier dans l'ordre ci-dessus est retenu. Le F1 TEST n'intervient jamais dans le choix.

`python -B -m src_fl.modele_demo` écrit :
- `results/metrics/fix4_choix_modele.csv` : fichier, SHA-256, hash canonique, provenance, F1 VAL, F1 TEST ;
- `config/modele_demo.json` : fichier, SHA-256, F1 VAL, F1 TEST, date, règle, trace du run Docker v2.

`config/modele_demo.json` n'est jamais réécrit : une relance vérifie que le choix recalculé est identique. Tous les consommateurs (NB08a v2, NB08b v2, 08c) chargent le modèle par `charger_modele_demo()`, qui vérifie le SHA-256 du fichier.

**Trace du run Docker v2** : elle est lue dans les sorties des runs, jamais écrite à la main, à partir du hash canonique du modèle (`hash_modele`, celui des registres).
- **Modèle global d'un round d'un run** : round, hash du global, hash du bloc du registre, racine de Merkle, et transaction Besu `registerGlobalModelHash` (hash, numéro de bloc), lus dans `historique.json` et `transactions.jsonl` de l'agrégateur.
- **Modèle d'entrée des runs** (`shared_v2/manifeste.json`) : round 1 et hash, marqué non ancré sur Besu, car `openRound` ne porte que le numéro de round.
- **Sinon** : aucune trace.

## 2. Explicabilité (NB08a v2, `notebooks/08a_shap_attention_v2.ipynb`, env_v2)

**Protocole de NB08a repris** : graine 42 ; attention sur 500 fenêtres TEST (`stratified_sample`, graine 42) ; SHAP `KernelExplainer` sur la moyenne temporelle, avec :
- 300 fenêtres TEST expliquées (graine 42) ;
- un fond de 100 fenêtres VAL (graine 43) ;
- `nsamples` = 500.

La PFI porte sur 1 000 fenêtres TEST (graine 44), avec 5 répétitions. Le contrôle de fidélité global (K ∈ {5, 10, 15, 20}) est également repris.

**Différences déclarées** :
- le modèle est lu dans `config/modele_demo.json` ;
- la classe est `src_fl.modele`, chargée en `strict=True` (NB08a utilisait une copie locale de la classe, en `strict=False`) ;
- la graine de `np.random` est fixée juste avant SHAP ;
- les sorties portent de nouveaux noms : `results/metrics/08v2_*`, `results/figures/08v2_*`, et les artefacts sont en `npz` au lieu de `pickle` ;
- NB08a et ses sorties restent inchangés.

**Alertes** :
- une alerte est une fenêtre TEST que le modèle prédit comme attaque ;
- **N = 30 alertes** sont tirées par graine 42 (`xai.tirer_alertes`) : l'ordre des classes d'attaque prédites est tiré, puis une fenêtre est tirée par classe ;
- les mêmes alertes servent à NB08a v2, NB08b v2 et 08c.

**Explication d'une alerte** (`xai.expliquer_instance(fenetre)`), pour l'instance affichée :
- SHAP de la classe prédite, même fond et `nsamples`, graine 42 avant chaque instance ;
- poids d'attention ;
- top-5 features : nom, valeur SHAP, signe, valeur (moyenne temporelle de la feature dans la fenêtre) ;
- temps de calcul mesuré.

**Fidélité par instance** : les top-k features SHAP de l'instance, avec k ∈ {1, 3, 5, 10}, sont remplacées sur les 15 pas par leur valeur de fond (moyenne du fond SHAP). On mesure la baisse de la probabilité de la classe prédite et on la compare à celle obtenue en remplaçant k features tirées au hasard (5 tirages, graine 42).

Les résultats sont rapportés tels quels, sans seuil : baisse moyenne top-k, baisse moyenne aléatoire, part des alertes où la baisse top-k dépasse la baisse aléatoire. Le tableau est écrit dans `results/metrics/08v2_fidelite_xai.csv`.

## 3. Table MITRE ATT&CK unique

`config/mitre_mapping.json` est la seule source de vérité. Elle donne :
- la version, MITRE ATT&CK Enterprise v19.2, avec des pages consultées le 09/10/2026 ;
- la source des classes, Neto et al., CICIoT2023, Sensors 2023 ;
- pour chacune des 34 classes : technique, nom officiel, tactiques, URL, niveau de correspondance, justification, citation de la page ATT&CK et description de la classe.

Les niveaux de correspondance sont les suivants :
- **explicite** : la page nomme le comportement ;
- **générale** : la description de la technique le couvre sans le nommer ;
- **parent** : seule la technique parente correspond.

Une classe sans correspondance fiable a une technique `null`, affichée « non associé ». Aucune technique n'est donnée par défaut. Le mapping est présenté comme un **contexte** pour l'analyste, jamais comme une attribution.

Les consommateurs lisent la table par `src_fl/mitre.py` :
- NB08b v2 et les rapports ;
- `dashboard/utils/blockchain_utils.py` ;
- les démos (via ce module) ;
- `demo_lab/llm_server/nb08b_prompt.py` ;
- `docker/llm-reporter`.

Les tables divergentes sont supprimées : T1105 par défaut, T0883 pour Mirai, SYN flood en T1498.001, etc.

**Artefacts historiques non modifiés**, exclus du contrôle de source unique et jamais utilisés pour afficher un mapping :
- `notebooks/08b_finetune_colab_v2.ipynb`, données d'entraînement de l'adaptateur LoRA (le LLM n'est pas réentraîné) ;
- `models/08b_colab_results_v2.json`, rapports et métriques précalculés de NB08b.

Leurs ID enregistrés sont comparés à la table, jamais pris comme vérité.

## 4. Rapports LLM ancrés (NB08b v2, `notebooks/08b_rapports_llm_v2.ipynb`, kernel env_v2 ; génération dans env_llm)

**LLM inchangé, sans réentraînement** : TinyLlama-1.1B-Chat-v1.0, avec l'adaptateur LoRA NB08b fusionné, en GGUF Q8_0 (llama.cpp), sur CPU. Le fichier est lu en lecture seule dans le cache partagé `config.paths.LLM_CACHE`.

Avant toute génération, deux SHA-256 sont vérifiés contre le fichier de provenance du GGUF :
- celui du GGUF lui-même ;
- celui de l'adaptateur de la v2 (`docker/shared/llm_adapter`).

**Entrée d'un rapport** (`rapports.construire_entree`) :
- classe prédite et score (probabilité softmax de la classe prédite) ;
- top-5 features SHAP **de l'instance** et pas d'attention maximal ;
- entrée de la table MITRE ;
- traçabilité : SHA-256 du fichier modèle et trace du run Docker v2 de `config/modele_demo.json` (§ 1), avec les hash donnés par préfixe de 16 caractères.

La classe réelle de la fenêtre n'est jamais donnée au rapport : elle sert seulement à l'évaluation.

**Prompt** : format d'entraînement de NB08b v2 (gabarit de conversation Zephyr), en anglais. Il demande exactement trois sections selon NIST SP 800-61 Rev. 3 : **DETECT, RESPOND, RECOVER**.

**Décodage** : glouton (température 0), `repeat_penalty` 1,15, 350 jetons au plus, comme dans la cellule 17 de NB08b v2.

**Rapport à gabarits** (`rapports.rapport_gabarit`) : mêmes faits, même structure, aucune génération.

**Contrôle de sortie** (`rapports.controle_sortie`), sans aucune correction du texte. Le rapport est marqué non conforme si :
- un ID ATT&CK cité est absent de la table ;
- un ID cité diffère de la technique de la classe ;
- la technique attendue n'est pas citée ;
- une classe « non associé » cite un ID ;
- une des 3 sections est absente.

**Sorties** :
- `results/llm_v2/entrees/<alerte>.json` ;
- `results/llm_v2/rapports/<alerte>__llm.json` et `<alerte>__gabarit.json`.

Un rapport par fichier. Un rapport déjà écrit pour la même entrée (empreinte SHA-256) est sauté, ce qui permet la reprise après une interruption.

**Jamais lus ni réutilisés** : `09_llm_reports`, `docker/output/llm-reporter/*`, `results/metrics/09_*`.

## 5. Fidélité des rapports (08c, `notebooks/08c_fidelite_rapports.ipynb`, env_v2)

Pour chaque rapport (LLM et gabarit, même entrée), les faits sont extraits du texte (`rapports.verifier_faits`) et vérifiés contre l'entrée.

| Type de fait | Fait extrait | Vérifié si |
|---|---|---|
| **classe** | nom d'une des 34 classes | c'est la classe prédite |
| **nombre** | décimal ou pourcentage, hors « SP 800-61 » et ID ATT&CK | égal, à la précision affichée, au score, au score en %, à une valeur SHAP (ou sa valeur absolue) ou à une valeur de feature de l'entrée |
| **feature** | nom d'une des 39 features | elle est dans le top-5 de l'entrée |
| **mitre** | ID ATT&CK | c'est la technique de la classe |
| **round** | « round n » | n est le round de la trace |
| **hash** | 8 à 64 caractères hexadécimaux, au moins un chiffre et une lettre | préfixe d'un hash de l'entrée |

Pour les features, les noms ambigus (protocoles, mots courants : `HTTP`, `TCP`, `Rate`, `Number`…) sont comptés seulement s'ils sont dans le top-5.

**Indicateurs par rapport** :
- nombre de faits, faits vérifiés, taux de faits non vérifiables ;
- couverture des faits attendus : classe, score, au moins une top feature, ID MITRE (ou mention « non associé »), round et hash si la trace en contient ;
- nombre de sections NIST présentes (sur 3) ;
- conformité du contrôle de sortie.

**Sorties** : `results/metrics/fix4_fidelite_rapports.csv` (une ligne par alerte et par type de rapport) et un résumé `fix4_fidelite_rapports_resume.json` comparant LLM et gabarit. Aucun seuil de réussite : les valeurs sont rapportées telles quelles.

## 6. Autres modifications

- **NB07 v2, texte seulement** : ALIE est précisée comme la variante **omnisciente** (μ et σ calculés sur les mises à jour des honnêtes), plus forte que l'attaque de Baruch et al. (2019), qui estime μ et σ sur les clients compromis. Aucune cellule de calcul ni sortie n'est modifiée. L'empreinte de `results/byzantin_v2/` et `results/metrics/07v2_*` reste inchangée.
- **Runtime Docker** (`docker/fl_v2/protocole.py`) : le state_dict global est reconstruit dans l'ordre du module avant l'attaque. Le bruit gaussien est ainsi tiré comme dans la simulation. Modification déclarée, datée et postérieure aux runs, dans `docker/PROTOCOLE_FIX3.md` ; les 3 runs Docker v2 ne sont pas refaits.

## 7. Ordre d'exécution

1. `python -B -m src_fl.modele_demo` (env_v2) ;
2. NB08a v2 (kernel env_v2) ;
3. NB08b v2 (kernel env_v2 ; génération des rapports par env_llm, lancée par le notebook) ;
4. 08c (kernel env_v2).
