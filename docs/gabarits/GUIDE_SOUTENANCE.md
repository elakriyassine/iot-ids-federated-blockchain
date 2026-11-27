# Guide de soutenance (v2)

Déroulé proposé : la présentation suit la chaîne de traitement, et chaque partie s'appuie sur une page des démos ou sur un fichier de résultats. Les chiffres de ce guide sont lus dans les fichiers de résultats.

## Avant la séance

- Lancer la console en un clic : `demo\lancer_demo.ps1` (conteneurs v2 existants, santé de la chaîne, serveur LLM v2, SHA du modèle, contrôle rapide, puis la console et le navigateur ; « Système prêt » seulement si tout est vert). Arrêt : `demo\arreter_demo.ps1`. Commandes détaillées : `docker/GUIDE_RUN_V2.md` (section « NB09 v2 et démos de la v2 »).
- Si la chaîne v2 n'est pas lancée, les démos restent utilisables : les vérifications on-chain affichent « NON CONFIRMÉ », jamais « vérifié ».
- Garder ouverts `README.md`, `docker/RESULTATS_FIX3.md` et `results/metrics/fix4c_resume.json`.

## Déroulé

### Problème et données

- **Message.** Détection d'intrusions IoT sur CICIoT2023, sans centraliser les données.
- **Faits.** Fenêtres de {{data.pas}} flux consécutifs de même classe, {{data.features}} variables, {{data.classes}} classes. Répartition aléatoire entre entraînement, validation et test ; {{data.n_test}} fenêtres de test.

### Modèle de détection

- **Message.** Un modèle unique, MSCNN-BiLSTM-Attention ({{mod.params}} paramètres), choisi sur la validation seulement.
- **Faits.** F1-macro validation {{mod.f1_val}}, test {{mod.f1_test}}, exactitude test {{mod.acc_test}}. Moyenne sur {{mod.graines}} graines en validation : {{mod.multiseed_moy}}.
- **Démo.** Console, page « Centre de détection » : démarrer le trafic, injecter une famille d'attaques, analyser la dernière alerte (SHAP de la fenêtre et attention, calculés en direct).

### Apprentissage fédéré et défense byzantine

- **Message.** Les agents entraînent localement ; un vote croisé avec confiance écarte les modèles malveillants.
- **Faits.** {{fl.config}}, F1-macro test {{fl.f1_test}}. Défense retenue sur la validation : {{b.defense}}. En simulation (collusion), F1-macro test {{b.2att_collusion_r1.v2}} contre {{b.2att_collusion_r1.fedavg}} pour FedAvg.
- **Démo.** Console, page « Apprentissage fédéré sécurisé » : activer la collusion ({{b.att.2att_collusion_r1}}) et lancer les rounds ; la défense {{b.defense}} fait baisser la confiance des attaquants jusqu'à leur exclusion, puis le modèle repart. L'onglet « Sécurité des échanges » montre des messages forgés refusés par la vérification du runtime.

### Système multi-agents et blockchain

- **Message.** Les mêmes règles tournent dans {{sma.agents}} agents SPADE et un agrégateur, avec des messages FIPA-ACL signés. Chaque round est enregistré sur Besu ({{f3.validateurs}} validateurs QBFT).
- **Faits.**
  - Collusion ({{b.att.2att_collusion_r1}}) : détection {{f3.2att_collusion_r1.detection}}, exclusion des deux attaquants {{f3.2att_collusion_r1.exclusion}}.
  - Critères (c), (d) et (e) satisfaits pour {{f3.ok.c_onchain_et_registres}} scénarios sur {{f3.n_scenarios}} ; (a') pour {{f3.ok.a_prime_linux_bit_a_bit}} sur {{f3.n_scenarios}}.
- **Démo.** Console, onglet « Déploiement réel Docker + Besu » : le run de collusion s'ouvre sur le round de l'exclusion ; états FSM des agents, décision, transactions Besu et gas.

### Preuve

- **Message.** Tout est recalculable depuis les fichiers des runs ; une falsification est détectée.
- **Démo.** Console, page « Preuve blockchain » : « Vérifier sur la blockchain » lit le contrat du run sur la chaîne v2 ; « Tenter une falsification » modifie une copie du registre d'un agent et la fraude est détectée.
- **Notebook.** `notebooks/09_fl_chain_mas_v2.ipynb` : recalcul de chaque round, test de falsification, statistiques des messages.

### Explication et rapport d'incident

- **Message.** Chaque alerte est expliquée et décrite dans un rapport dont on sait quelle partie vient du code et laquelle vient du LLM.
- **Faits.**
  - Sur {{f4c.llm_v2.n}} alertes de test, LLM v2 : conformité {{f4c.llm_v2.conformite}}, faits non vérifiables {{f4c.llm_v2.nv}}.
  - LLM actuel : conformité {{f4c.llm.conformite}}, faits non vérifiables {{f4c.llm.nv}}.
  - Base choisie sur la validation : TinyLlama {{f4c.val.tinyllama.c5}} contre Qwen2.5 {{f4c.val.qwen2.5.c5}} au critère de contenu.
- **Démo.** Console, enquête d'une alerte : « Générer le rapport » affiche le rapport de l'analyste SOC : DETECT écrit par le code à partir des faits vérifiés, puis les sections du LLM v2 au fil de la génération (gabarit v2 si son serveur ne répond pas, indiqué comme tel) ; le texte brut complet reste consultable.

### Résultats tels qu'ils sont et perspectives

- **Sign-flip dans Docker.** Pas de détection ; les décisions diffèrent de NB07 v2 à cause de la plateforme (Windows / Linux).
- **Bruit gaussien.** Mêmes décisions, avec deux écarts du runtime : l'ordre de tirage du bruit (corrigé pour les runs futurs) et la mise à jour d'un honnête non reproductible.
- **Perspectives.** Défense contre le sign-flip indépendante de la plateforme, déterminisme inter-plateformes, conservation des modèles globaux par round, annotation humaine des rapports.

## Questions probables

- **Pourquoi un vote plutôt que Krum ou la médiane ?** Le vote produit une décision par agent, enregistrable sur la chaîne et explicable. Les défenses robustes classiques sont comparées dans NB07 v2 (`results/metrics/07v2_synthese.csv`).
- **La blockchain décide-t-elle ?** Non. Elle enregistre et permet de vérifier ; la décision est recalculée par chaque agent et par l'agrégateur, et le contrat applique les mêmes règles de confiance.
- **Le LLM peut-il inventer des faits ?** La section DETECT est écrite par le code ; le contrôle de sortie et la vérification des faits mesurent le reste (`results/metrics/fix4c_comparaison_rapports.csv`). Le texte n'est jamais corrigé.
- **Pourquoi TinyLlama plutôt que Qwen2.5 ?** Choix fait sur la validation par une règle fixée avant l'entraînement (`docs/PROTOCOLE_FIX4C.md`).
