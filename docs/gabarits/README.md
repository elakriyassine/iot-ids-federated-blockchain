# PFE — Détection d'intrusions IoT par apprentissage fédéré, défense byzantine, système multi-agents et blockchain (v2)

Un modèle de détection d'intrusions est entraîné de façon fédérée par des agents IoT. Les agents se surveillent par un vote croisé avec confiance et exclusion, échangent par un système multi-agents, et enregistrent chaque round sur une blockchain privée. Chaque alerte est expliquée, rattachée à MITRE ATT&CK et décrite dans un rapport d'incident.

Ce document décrit l'état de la **v2**. Les chiffres viennent des fichiers de résultats ; `docs/verifier_chiffres.py` vérifie que chacun y existe.

## Chaîne de traitement

- **Données.** CICIoT2023 : {{data.lignes}} lignes lues dans {{data.fichiers}} fichiers. Une fenêtre regroupe {{data.pas}} flux consécutifs de même classe, décrits par {{data.features}} variables ; {{data.classes}} classes. Les fenêtres sont réparties de façon aléatoire entre entraînement, validation et test ; le jeu de test compte {{data.n_test}} fenêtres.
- **Modèle unique.** MSCNN-BiLSTM-Attention, {{mod.params}} paramètres, choisi sur la validation (NB04). Le même modèle sert à la simulation, au runtime Docker et aux démos (`config/modele_demo.json`, SHA-256 `{{mod.sha}}…`).
- **Apprentissage fédéré.** Configuration retenue sur la validation (NB05) : {{fl.config}}, partition {{fl.scenario}}, {{fl.rounds}} rounds.
- **Défense byzantine.** {{b.defense}} (NB07 v2). Chaque agent évalue le modèle de chaque pair sur sa validation locale et vote ; le consensus est pris à la majorité relative des votants. La confiance augmente ou baisse selon le consensus, et un agent est exclu sous le seuil. Les règles sont celles du code des agents (`docker/agent/contracts.py`) et du contrat `FLTrustRegistry`.
- **Système multi-agents.** {{sma.agents}} agents IoT et un agrégateur SPADE échangent des messages FIPA-ACL sur un serveur XMPP. TLS est vérifié contre l'autorité locale de la v2, et la présence des agents est contrôlée avant chaque round. Chaque message est signé (EIP-191) avec la clé du compte Besu de son émetteur. Les poids circulent en safetensors par un Redis protégé par mot de passe ; XMPP ne porte que les hash et les clés.
- **Blockchain.** Hyperledger Besu, consensus QBFT, {{f3.validateurs}} validateurs (une défaillance byzantine tolérée : f = {{f3.f_tolere}}). Le contrat `FLTrustRegistry` reçoit, à chaque round, le hash de chaque mise à jour, chaque vote, le consensus, la confiance, le hash du modèle global et la racine de Merkle du bloc. Un registre identique est tenu par les {{sma.agents}} agents et l'agrégateur.
- **Explicabilité par instance.** Pour l'alerte affichée : SHAP (KernelExplainer, protocole NB08a v2) et attention temporelle, calculés sur cette fenêtre.
- **MITRE ATT&CK.** Table unique `config/mitre_mapping.json`. La technique est donnée comme contexte, pas comme attribution.
- **Rapport d'incident hybride.** La section DETECT est écrite par le code à partir des faits vérifiés. ANALYSIS, RESPOND et RECOVER sont rédigées par le LLM v2 ({{f4c.base}} et adaptateur LoRA v2, époque {{f4c.epoque}}). Les actions viennent de playbooks sourcés : NIST SP 800-61r3, NIST CSF 2.0, CISA.

## Chiffres clés

**Modèle de détection (NB04, `models/04_best_main_config.json`)**

| | Valeur |
|---|---|
| F1-macro validation | {{mod.f1_val}} |
| F1-macro test | {{mod.f1_test}} |
| Exactitude test | {{mod.acc_test}} |
| F1-macro validation, moyenne sur {{mod.graines}} graines | {{mod.multiseed_moy}} (écart type {{mod.multiseed_et}}) |

**Apprentissage fédéré (NB05)** : F1-macro test {{fl.f1_test}}, soit {{fl.ecart}} de moins que le modèle centralisé.

**Défense byzantine en simulation (NB07 v2, F1-macro test moyen sur {{b.0att.graines}} graines)**

| Scénario | FedAvg | {{b.defense}} |
|---|---|---|
| sans attaque | {{b.0att.fedavg}} | {{b.0att.v2}} |
| sign-flip | {{b.1att_sign_flip_r1.fedavg}} | {{b.1att_sign_flip_r1.v2}} |
| bruit gaussien | {{b.1att_bruit_gaussien_r1.fedavg}} | {{b.1att_bruit_gaussien_r1.v2}} |
| collusion | {{b.2att_collusion_r1.fedavg}} | {{b.2att_collusion_r1.v2}} |

La matrice complète compte {{b.n_configs}} configurations (`results/metrics/07v2_synthese.csv`).

## Runs Docker multi-agents avec Besu

Trois scénarios, {{f3.1att_bruit_gaussien_r1.rounds}} rounds chacun, comparés à la simulation NB07 v2 (Windows) et à la même simulation exécutée sous Linux dans l'image des agents (`results/metrics/fix3_resume.json`).

| Scénario | Attaquant(s) | Détection | Exclusion | F1 test Docker | F1 test NB07 v2 | F1 test sim. Linux |
|---|---|---|---|---|---|---|
| bruit gaussien | {{b.att.1att_bruit_gaussien_r1}} | {{f3.1att_bruit_gaussien_r1.detection}} | {{f3.1att_bruit_gaussien_r1.exclusion}} | {{f3.1att_bruit_gaussien_r1.f1_docker}} | {{f3.1att_bruit_gaussien_r1.f1_sim}} | {{f3.1att_bruit_gaussien_r1.f1_linux}} |
| collusion | {{b.att.2att_collusion_r1}} | {{f3.2att_collusion_r1.detection}} | {{f3.2att_collusion_r1.exclusion}} | {{f3.2att_collusion_r1.f1_docker}} | {{f3.2att_collusion_r1.f1_sim}} | {{f3.2att_collusion_r1.f1_linux}} |
| sign-flip | {{b.att.1att_sign_flip_r1}} | {{f3.1att_sign_flip_r1.detection}} | {{f3.1att_sign_flip_r1.exclusion}} | {{f3.1att_sign_flip_r1.f1_docker}} | {{f3.1att_sign_flip_r1.f1_sim}} | {{f3.1att_sign_flip_r1.f1_linux}} |

**Critères fixés avant les runs (`docker/PROTOCOLE_FIX3.md`) :**
- **(c)** on-chain conforme aux registres, registres identiques et intègres : satisfait pour {{f3.ok.c_onchain_et_registres}} scénarios sur {{f3.n_scenarios}} ;
- **(d)** aucun message non signé accepté, aucun honnête exclu : {{f3.ok.d_securite}} sur {{f3.n_scenarios}} ;
- **(e)** phases coordonnées par des messages ACL valides : {{f3.ok.e_phases_acl}} sur {{f3.n_scenarios}} ;
- **(a')** décisions et F1 de validation identiques bit à bit à la simulation sous Linux : {{f3.ok.a_prime_linux_bit_a_bit}} sur {{f3.n_scenarios}} ;
- **(a)** décisions identiques à NB07 v2 (Windows) : {{f3.ok.a_decisions_identiques}} sur {{f3.n_scenarios}} ;
- **(b)** écart de F1 de validation à NB07 v2 dans la tolérance : {{f3.ok.b_val_f1}} sur {{f3.n_scenarios}}.

**Causes des écarts (`docker/RESULTATS_FIX3.md`) :**
- **Sign-flip.** Docker est identique bit à bit à la simulation sous Linux. L'écart avec NB07 v2 vient de la plateforme (Windows / Linux) : les scores des votants sur le modèle de l'attaquant restent à la marge des seuils de vote, et le consensus diffère à quelques rounds.
- **Bruit gaussien.** Les décisions sont identiques, mais deux écarts du runtime existent. Le bruit est tiré dans un autre ordre des tenseurs (ordre corrigé pour les runs futurs). La mise à jour d'un agent honnête n'est pas reproductible d'un run à l'autre (non-déterminisme d'exécution).

**Coûts mesurés (`results/metrics/fix3_cout_*.csv`) :**

| Scénario | Transactions | Gas total | Durée moyenne d'un round | Part de la blockchain |
|---|---|---|---|---|
| bruit gaussien | {{f3.1att_bruit_gaussien_r1.tx}} | {{f3.1att_bruit_gaussien_r1.gas_m}} | {{f3.1att_bruit_gaussien_r1.t_round}} | {{f3.1att_bruit_gaussien_r1.part_bc}} |
| collusion | {{f3.2att_collusion_r1.tx}} | {{f3.2att_collusion_r1.gas_m}} | {{f3.2att_collusion_r1.t_round}} | {{f3.2att_collusion_r1.part_bc}} |
| sign-flip | {{f3.1att_sign_flip_r1.tx}} | {{f3.1att_sign_flip_r1.gas_m}} | {{f3.1att_sign_flip_r1.t_round}} | {{f3.1att_sign_flip_r1.part_bc}} |

Transactions annulées : {{f3.revert}}. Messages ACL refusés sur les trois runs : {{f3.refus_total}} ; agents honnêtes exclus : {{f3.honnetes_exclus_total}}.

## Vérification indépendante des runs (NB09 v2)

`notebooks/09_fl_chain_mas_v2.ipynb` relit les fichiers de chaque run et recalcule, pour chaque round :
- la racine de Merkle et le hash du bloc ;
- les votes, le consensus, la confiance, les exclusions et les poids ;
- le hash du modèle final.

Il compare le tout aux registres, à l'historique et à la vérification on-chain enregistrée. Il lit aussi le contrat si la chaîne v2 est lancée. Le notebook teste enfin la détection d'une falsification d'une copie en mémoire et compte les messages FIPA-ACL.

<!--si:n9-->| Scénario | Rounds conformes | Falsifications détectées | Messages reçus acceptés | Refus |
|---|---|---|---|---|
| bruit gaussien | {{n9.1att_bruit_gaussien_r1.rounds_ok}} sur {{n9.1att_bruit_gaussien_r1.rounds}} | {{n9.1att_bruit_gaussien_r1.falsif_ok}} sur {{n9.1att_bruit_gaussien_r1.falsif}} | {{n9.1att_bruit_gaussien_r1.acl_acceptes}} | {{n9.1att_bruit_gaussien_r1.acl_refuses}} |
| collusion | {{n9.2att_collusion_r1.rounds_ok}} sur {{n9.2att_collusion_r1.rounds}} | {{n9.2att_collusion_r1.falsif_ok}} sur {{n9.2att_collusion_r1.falsif}} | {{n9.2att_collusion_r1.acl_acceptes}} | {{n9.2att_collusion_r1.acl_refuses}} |
| sign-flip | {{n9.1att_sign_flip_r1.rounds_ok}} sur {{n9.1att_sign_flip_r1.rounds}} | {{n9.1att_sign_flip_r1.falsif_ok}} sur {{n9.1att_sign_flip_r1.falsif}} | {{n9.1att_sign_flip_r1.acl_acceptes}} | {{n9.1att_sign_flip_r1.acl_refuses}} |

Source : `results/metrics/09v2_resume.json`.<!--sinon-->Les résultats seront écrits dans `results/metrics/09v2_*` à l'exécution du notebook ; ce document est alors régénéré par `python -B docs/generer_docs.py`.<!--fin-->

## Rapports d'incident

**Choix de la base du LLM v2** (validation, {{f4c.val.tinyllama.n}} exemples). Part des rapports qui passent le critère de contenu rédigé : TinyLlama {{f4c.val.tinyllama.c5}}, Qwen2.5 {{f4c.val.qwen2.5.c5}}. Base retenue : {{f4c.base}}.

**Évaluation sur {{f4c.llm_v2.n}} alertes du jeu de test (08e)**

| Rapport | Conformité complète | MITRE conforme | Faits non vérifiables (taux moyen) |
|---|---|---|---|
| gabarits | {{f4c.gabarit.conformite}} | {{f4c.gabarit.mitre}} | {{f4c.gabarit.nv}} |
| LLM actuel (NB08b) | {{f4c.llm.conformite}} | {{f4c.llm.mitre}} | {{f4c.llm.nv}} |
| LLM v2 (hybride) | {{f4c.llm_v2.conformite}} | {{f4c.llm_v2.mitre}} | {{f4c.llm_v2.nv}} |

Rapports du LLM v2 dont le contenu rédigé passe le critère : {{f4c.llm_v2.contenu}}. Durée moyenne d'un rapport sur CPU : {{f4c.llm_v2.duree}}. Critères fixés avant le calcul : {{f4c.criteres_ok}} sur {{f4c.criteres_n}} atteints, d'où le rapport affiché par les démos : `{{f4c.rapport_demo}}` (`results/metrics/fix4c_resume.json`). La section DETECT écrite par le code favorise la conformité et le contrôle MITRE par construction ; le taux de faits non vérifiables et le critère de contenu mesurent ce que le LLM rédige.

## Démos

Trois applications Streamlit, avec le Python de `C:\PFE_IOT\env_v2` : `dashboard`, `demo_soc` et `demo_lab`. Chacune a une page « Système v2 » :
- modèle de la démo ;
- explication de l'instance affichée ;
- rapport d'incident choisi par `rapport_demo`, avec l'origine de chaque section (code ou LLM) ;
- rejeu d'un round d'un run multi-agents ;
- vérification du run, hors ligne puis sur la chaîne v2.

Commandes : `docker/GUIDE_RUN_V2.md`, section « NB09 v2 et démos de la v2 ».

## Démo de soutenance

- **Une seule application, entièrement v2 : `demo_lab`.** Pages « Flux SOC en direct », « Détection et explication », « Apprentissage fédéré et multi-agents », « Preuve blockchain » et « Rapport d'incident », plus un mode présentation qui les enchaîne sur la collusion ({{b.att.2att_collusion_r1}}, défense {{b.defense}}). Dans `demo_lab`, le contenu de la page « Système v2 » est réparti dans ces pages.
- **Lancement en un clic.** `demo\lancer_demo.ps1` démarre les conteneurs v2 existants (validateurs Besu, Redis, Prosody), attend la santé de la chaîne, lance le serveur LLM v2 puis `demo_lab`, et ouvre le navigateur ; arrêt : `demo\arreter_demo.ps1`.
- **Interfaces complémentaires.** `demo_soc` et `dashboard` restent disponibles, avec leur page « Système v2 », mais ne font pas partie du parcours de soutenance.

## Console SOC de soutenance

- **Trois pages, entièrement v2.** « Centre de détection » (trafic CICIoT2023 diffusé en flux, injection d'une famille d'attaques, alertes, explication SHAP et attention, rapport d'incident du LLM v2 affiché section par section), « Apprentissage fédéré sécurisé » ({{sma.agents}} agents, défense {{b.defense}}, agents malveillants choisis par une règle lue dans les résultats de NB07 v2, sécurité des échanges, déploiement réel Docker + Besu), « Preuve blockchain » (vérification du run sur la chaîne v2, tentatives de falsification détectées, coût). Une démonstration guidée enchaîne les trois pages ; un bouton remet la console à l'état de départ.
- **Lancement.** `demo\lancer_demo.ps1` vérifie la chaîne, le serveur LLM v2, le SHA du modèle et lance `check_demo_lab.py --besu live --rapide` avant d'ouvrir la console ; arrêt : `demo\arreter_demo.ps1`.
- **Provenance.** Chaque bloc porte une ligne de source et une info-bulle « ⓘ provenance » ; la légende des étiquettes est dans la barre latérale.

## Contrôles

```powershell
C:\PFE_IOT\env_v2\Scripts\python.exe -B -m unittest tests.test_fix4b tests.test_fix4c tests.test_fix4 tests.test_fix3 tests.test_fix3b tests.test_src_fl tests.test_v2_isolation
C:\PFE_IOT\env_v2\Scripts\python.exe -B -m unittest discover -s demo_lab/tests
C:\PFE_IOT\env_v2\Scripts\python.exe -B -m unittest discover -s dashboard -p "test_*.py"
C:\PFE_IOT\env_v2\Scripts\python.exe -B demo_lab\check_demo_lab.py --besu offline
python -B docs\verifier_chiffres.py
```

## Perspectives

- **Sign-flip.** Une défense qui reconnaît cette attaque quelle que soit la plateforme. Dans le run Docker, le vote ne l'a pas détectée ; le contrôle de direction des mises à jour (vote v3, v4) est étudié dans NB07 v2.
- **Déterminisme.** Rendre les calculs identiques entre plateformes (Windows / Linux) et d'une exécution à l'autre, pour que la simulation et le runtime coïncident bit à bit.
- **Modèles globaux.** Conserver le modèle global de chaque round, afin de recalculer aussi l'agrégation de chaque round, et pas seulement le hash du modèle final.
- **Chaîne.** Exporter les journaux d'événements du contrat avec chaque run, pour comparer la chaîne même quand elle est arrêtée.
- **Rapports.** Faire annoter par des analystes la pertinence et la clarté des sections rédigées par le LLM.

## Documents

- `docs/ONE_PAGER.md` : le projet en une page.
- `docs/GUIDE_SOUTENANCE.md` : déroulé de la soutenance et de la démonstration.
- `ERRATA_ET_PRECISIONS.md` : précisions et historique (section « Précisions pour la v2 »).
- `docker/GUIDE_RUN_V2.md` : lancer les runs, NB09 v2 et les démos.
- `docker/RESULTATS_FIX3.md`, `docs/PROTOCOLE_FIX4.md`, `docs/PROTOCOLE_FIX4C.md` : protocoles et résultats détaillés.
