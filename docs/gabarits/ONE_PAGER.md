# Le projet en une page (v2)

**Problème.** Détecter des intrusions dans un parc IoT sans centraliser les données, en résistant à des agents malveillants, avec une trace vérifiable de chaque décision et un rapport d'incident lisible.

**Approche.**
- **Données.** CICIoT2023. Fenêtres de {{data.pas}} flux consécutifs de même classe, {{data.features}} variables, {{data.classes}} classes ; répartition aléatoire entre entraînement, validation et test.
- **Modèle unique.** MSCNN-BiLSTM-Attention ({{mod.params}} paramètres), choisi sur la validation : F1-macro validation {{mod.f1_val}}, test {{mod.f1_test}}.
- **Apprentissage fédéré.** {{fl.config}}, F1-macro test {{fl.f1_test}}.
- **Défense byzantine.** {{b.defense}} : vote croisé des agents, majorité relative, confiance et exclusion. Ce sont les mêmes règles dans la simulation, dans les agents Docker et dans le contrat.
- **Système multi-agents.** SPADE / XMPP : {{sma.agents}} agents IoT et un agrégateur, messages FIPA-ACL, TLS vérifié, présence. Les messages sont signés (EIP-191) ; les poids circulent en safetensors par un Redis protégé.
- **Blockchain.** Hyperledger Besu QBFT à {{f3.validateurs}} validateurs. Chaque round est scellé dans un registre (racine de Merkle) et enregistré dans le contrat `FLTrustRegistry`.
- **Explicabilité et rapport.** SHAP et attention pour l'alerte affichée, technique MITRE ATT&CK en contexte. Le rapport d'incident est hybride : DETECT écrit par le code, ANALYSIS, RESPOND et RECOVER rédigées par le LLM v2 ({{f4c.base}} et adaptateur LoRA).

**Résultats.**

| Mesure | Valeur | Source |
|---|---|---|
| F1-macro test du modèle | {{mod.f1_test}} | NB04 |
| F1-macro test fédéré | {{fl.f1_test}} | NB05 |
| F1-macro test, collusion, {{b.defense}} | {{b.2att_collusion_r1.v2}} (FedAvg : {{b.2att_collusion_r1.fedavg}}) | NB07 v2 |
| Runs Docker : on-chain conforme aux registres (c) | {{f3.ok.c_onchain_et_registres}} sur {{f3.n_scenarios}} | runs Docker v2 |
| Runs Docker : sécurité (d) et phases ACL (e) | {{f3.ok.d_securite}} et {{f3.ok.e_phases_acl}} sur {{f3.n_scenarios}} | runs Docker v2 |
| Runs Docker identiques bit à bit à la simulation Linux (a') | {{f3.ok.a_prime_linux_bit_a_bit}} sur {{f3.n_scenarios}} | runs Docker v2 |
| Collusion : exclusion des deux attaquants | {{f3.2att_collusion_r1.exclusion}} | runs Docker v2 |
| Rapports LLM v2 conformes, sur {{f4c.llm_v2.n}} alertes | {{f4c.llm_v2.conformite}} (LLM actuel : {{f4c.llm.conformite}}) | 08e |
| Faits non vérifiables, LLM v2 | {{f4c.llm_v2.nv}} (LLM actuel : {{f4c.llm.nv}}) | 08e |

**Écarts déclarés.**
- **Sign-flip.** Les décisions de Docker diffèrent de NB07 v2 (effet de plateforme Windows / Linux), et l'attaquant n'est pas détecté dans Docker.
- **Bruit gaussien.** Deux écarts du runtime (ordre de tirage du bruit, corrigé pour les runs futurs ; mise à jour d'un honnête non reproductible), sans effet sur les décisions.

**Perspectives.** Défense contre le sign-flip indépendante de la plateforme ; déterminisme inter-plateformes ; conservation des modèles globaux de chaque round ; annotation humaine des rapports.

**Démonstration.** Pages « Système v2 » du dashboard, de demo_soc et de demo_lab (`docker/GUIDE_RUN_V2.md`) ; vérification des runs par `notebooks/09_fl_chain_mas_v2.ipynb`.
