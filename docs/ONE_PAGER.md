<!-- Document généré par docs/generer_docs.py à partir de docs/gabarits/ONE_PAGER.md : chiffres lus dans les fichiers de résultats (docs/chiffres_v2.py). Ne pas modifier à la main : modifier le gabarit puis régénérer. -->
# Le projet en une page (v2)

**Problème.** Détecter des intrusions dans un parc IoT sans centraliser les données, en résistant à des agents malveillants, avec une trace vérifiable de chaque décision et un rapport d'incident lisible.

**Approche.**
- **Données.** CICIoT2023. Fenêtres de 15 flux consécutifs de même classe, 39 variables, 34 classes ; répartition aléatoire entre entraînement, validation et test.
- **Modèle unique.** MSCNN-BiLSTM-Attention (229 603 paramètres), choisi sur la validation : F1-macro validation 0,8564, test 0,8245.
- **Apprentissage fédéré.** FedAvg+TL, F1-macro test 0,7921.
- **Défense byzantine.** Vote_Confiance_v2 : vote croisé des agents, majorité relative, confiance et exclusion. Ce sont les mêmes règles dans la simulation, dans les agents Docker et dans le contrat.
- **Système multi-agents.** SPADE / XMPP : 5 agents IoT et un agrégateur, messages FIPA-ACL, TLS vérifié, présence. Les messages sont signés (EIP-191) ; les poids circulent en safetensors par un Redis protégé.
- **Blockchain.** Hyperledger Besu QBFT à 4 validateurs. Chaque round est scellé dans un registre (racine de Merkle) et enregistré dans le contrat `FLTrustRegistry`.
- **Explicabilité et rapport.** SHAP et attention pour l'alerte affichée, technique MITRE ATT&CK en contexte. Le rapport d'incident est hybride : DETECT écrit par le code, ANALYSIS, RESPOND et RECOVER rédigées par le LLM v2 (TinyLlama/TinyLlama-1.1B-Chat-v1.0 et adaptateur LoRA).

**Résultats.**

| Mesure | Valeur | Source |
|---|---|---|
| F1-macro test du modèle | 0,8245 | NB04 |
| F1-macro test fédéré | 0,7921 | NB05 |
| F1-macro test, collusion, Vote_Confiance_v2 | 0,7751 (FedAvg : 0,0020) | NB07 v2 |
| Runs Docker : on-chain conforme aux registres (c) | 3 sur 3 | runs Docker v2 |
| Runs Docker : sécurité (d) et phases ACL (e) | 3 et 3 sur 3 | runs Docker v2 |
| Runs Docker identiques bit à bit à la simulation Linux (a') | 2 sur 3 | runs Docker v2 |
| Collusion : exclusion des deux attaquants | R7 | runs Docker v2 |
| Rapports LLM v2 conformes, sur 60 alertes | 96,7 % (LLM actuel : 50,0 %) | 08e |
| Faits non vérifiables, LLM v2 | 0,36 % (LLM actuel : 6,09 %) | 08e |

**Écarts déclarés.**
- **Sign-flip.** Les décisions de Docker diffèrent de NB07 v2 (effet de plateforme Windows / Linux), et l'attaquant n'est pas détecté dans Docker.
- **Bruit gaussien.** Deux écarts du runtime (ordre de tirage du bruit, corrigé pour les runs futurs ; mise à jour d'un honnête non reproductible), sans effet sur les décisions.

**Perspectives.** Défense contre le sign-flip indépendante de la plateforme ; déterminisme inter-plateformes ; conservation des modèles globaux de chaque round ; annotation humaine des rapports.

**Démonstration.** Pages « Système v2 » du dashboard, de demo_soc et de demo_lab (`docker/GUIDE_RUN_V2.md`) ; vérification des runs par `notebooks/09_fl_chain_mas_v2.ipynb`.
