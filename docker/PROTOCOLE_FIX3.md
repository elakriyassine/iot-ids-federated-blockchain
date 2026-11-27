# Protocole — run multi-agents Docker + Besu, validation simulation ↔ Docker

*Rédigé le 07/10/2026, avant tout run Docker ; à commiter avant le premier run. Aucun critère n'est modifié après exécution.*

**Modification déclarée (09/10/2026), ajoutée avant tout run : coordination SPADE / XMPP FIPA-ACL.** Le run est un vrai système multi-agents : 6 agents SPADE (5 agents IoT, 1 agent agrégateur) sur le serveur XMPP Prosody de la v2. Règles et critères (a) à (d) inchangés ; critère (e) ajouté (phases coordonnées par messages ACL valides). Voir « Système multi-agents SPADE / XMPP ».

**Modification déclarée (09/10/2026) : limites mémoire relevées avant tout run pour éviter un arrêt par manque de mémoire ; limites CPU (profils IoT), règles et critères inchangés.** Chaque limite mémoire vaut au moins 1,5 fois le pic mesuré dans le test multi-agents SPADE / XMPP (Windows) : ESP32 320 → 800 Mo (pic 526 Mo), RPi_Zero 576 → 800 Mo (pic 509 Mo), agrégateur 576 → 896 Mo (pic 595 Mo) ; RPi_3 (1 088 Mo, pic 526 Mo), Jetson_Nano et Gateway (2 112 Mo, pics 508 et 510 Mo) dépassent déjà ce seuil et sont inchangés. Somme des limites : 8 064 Mo pour le projet `pfe-v2-fix3` (6 agents, Prosody, Redis) + 6 144 Mo pour les 4 validateurs = 14 208 Mo ; ce sont des plafonds, l'utilisation réelle est mesurée par `docker stats` pendant chaque run.

**Corrections déclarées (09/10/2026), après le run de fumée `2att_collusion_r1 -Rounds 2` et avant les runs complets ; règles et critères inchangés.**

1. **Présence XMPP.** Constat : à chaque round du run de fumée, l'agent agrégateur a attendu 300 s puis noté les 5 agents absents, alors qu'ils étaient connectés et ont participé au round (abonnements de présence bien échangés d'après les journaux SPADE). La détection reposait uniquement sur le gestionnaire de présence de SPADE, mis à jour par l'événement `changed_status` du roster de slixmpp (présence `show=chat`) ; avec Prosody, ce gestionnaire n'a jamais marqué les agents disponibles (Prosody ne journalise pas les stanzas de présence au niveau `info` : le mécanisme exact n'a pas été observé). Correction : l'agent agrégateur écoute directement tous les stanzas de présence (événement slixmpp `presence`, avant tout filtrage du roster) et journalise chaque agent vu disponible ; chaque agent IoT envoie une présence dirigée à l'agrégateur au démarrage, après l'abonnement, puis toutes les 15 s (remise par le serveur même sans abonnement, RFC 6121 § 4.6). Contrôle : en run de fumée (`PRESENCE_OBLIGATOIRE=1`), l'agrégateur s'arrête en erreur et `v2_run_scenario.ps1` échoue si un agent n'est pas détecté ; en run complet, une absence est signalée. La présence ne conditionne que l'ouverture du round : aucun effet sur les décisions.
2. **Écart numérique constaté (aucune correction, déjà couvert par l'écart 1 et le critère (b)).** Rounds 1 et 2 du run de fumée comparés au JSON de simulation : consensus, confiance, exclus, actifs, malveillants et votes identiques (votes coordonnés des colluders compris) ; F1 VAL 0,5368 contre 0,5310 (écart 0,0057 ≤ 0,01). Les hash des 5 mises à jour du round 1 diffèrent de leur recalcul local, pour les mêmes données (empreintes vérifiées), graines et nombre de threads (4) : différences d'arrondi entre les builds torch Linux (conteneurs) et Windows (simulation). Elles restent sans effet sur les F1 de RPi_3 et Jetson_Nano, faibles pour ESP32 (0,002) et sont amplifiées par le sign-flip ×5 des deux colluders, dont la moyenne forme le modèle global du round 1. Chaque agent journalise désormais sa configuration torch (version, threads, MKL, oneDNN).
3. **Vérification on-chain.** Les événements `TrustUpdated` et `AgentExcluded` sont sélectionnés par leur signature (topic 0) et décodés strictement : les avertissements `MismatchedABI` (autres événements du même reçu) disparaissent, la vérification est inchangée (run de fumée revérifié : 2/2 rounds conformes, aucun avertissement).
4. **Contrôle de présence du script (après le 2e run de fumée, 09/10/2026).** Constat : au 2e run de fumée, les 5 agents ont été vus disponibles avant l'ouverture du round 1 (round ouvert 18 s après le lancement, sans attente) et sont restés disponibles au round 2 (`historique.json` : 5 présents, aucun absent à chaque round). Pourtant `v2_run_scenario.ps1` a déclaré l'échec et sauté la vérification on-chain. Cause : sous PowerShell 5.1, `ConvertFrom-Json` passe le tableau `historique.json` comme un seul objet dans le pipeline ; le contrôle lisait alors les 2 rounds ensemble (« R1 2 ») et comptait un absent fantôme dans deux listes vides. Correction : le contrôle est fait par `docker/v2_controle_presence.py`. Il vérifie dans `historique.json` que les 5 agents sont présents à chaque round. Il rejoue aussi le journal de l'agrégateur : à l'ouverture de chaque round, chacun des 5 agents doit avoir été vu `disponible`, sans `indisponible` postérieur. Il refuse toute ligne `absents`. Testé sur le journal du 2e run de fumée (OK) et sur des journaux modifiés où un agent manque ou part avant le round 2 (échec). Échec en run de fumée, avertissement en run complet, comme avant. Vérification on-chain du 2e run de fumée exécutée seule ensuite : 2/2 rounds conformes, registres identiques et intègres. Aucun effet sur les décisions.

**Ajout déclaré (09/10/2026), après le run de fumée et avant les runs complets : référence de simulation calculée sous Linux et critère (a') ; critères (a) à (e) inchangés.** Motif : l'écart numérique Linux / Windows constaté au run de fumée (correction 2) empêche de tester l'égalité bit à bit entre Docker et NB07 v2 ; une référence calculée sur la plateforme des conteneurs le permet. `docker/v2_sim_linux.ps1` exécute `src_fl/simulation.py` (`executer_config`, `Vote_Confiance_v2`, graine 42) dans l'image `pfe-v2-fix3-runtime` (torch 2.11.0, 4 threads, 1 thread inter-opérations, comme les agents), conteneur `v2-sim-linux` sans réseau, code et données en lecture seule. Paramètres et attaquants : ceux des JSON de NB07 v2 (via `shared_v2/scenarios`, vérifiés contre le protocole de NB05). Données : cellule « données » de NB07 v2. Avant tout calcul, les indices locaux de chaque agent et le modèle de départ sont vérifiés contre `shared_v2/manifeste.json` (données des agents Docker). Sorties : `results/byzantin_v2_linux/` (runs au format NB07 v2, `environnement.json` avec la configuration torch, `journal.log`), jamais `results/byzantin_v2/`, dont l'empreinte reste inchangée. Lancée une fois, avant les 3 runs complets. Contrôle préalable : le même pilote exécuté sur l'hôte Windows reproduit bit à bit le round 1 de NB07 v2 (décisions, scores, F1 VAL ; `tests/test_fix3.py`, `SimulationLinux`). NB07 v2 (Windows) reste la référence des critères (a) et (b) ; (a') est rapporté à côté, tel quel.

**Modification déclarée (09/10/2026), postérieure aux 3 runs complets : ordre de tirage du bruit gaussien, pour les runs futurs.**

- **Constat** (`docker/RESULTATS_FIX3.md`, cause 2 de `1att_bruit_gaussien_r1`) : dans le runtime, le modèle global de l'agent vient d'un blob safetensors, dont l'ordre des clés diffère de celui du module. Or `attaques.bruit_gaussien` tire le bruit tenseur par tenseur dans l'ordre des clés. Avec la même graine, le bruit était donc réparti autrement que dans la simulation : même loi, autre réalisation.
- **Correction** : `docker/fl_v2/protocole.mise_a_jour_locale` reconstruit le state_dict global dans l'ordre du module avant l'entraînement et l'attaque (`ordre_module` : chargement dans le modèle, puis `state_dict()`, copie). Les valeurs, l'entraînement local et le sign-flip sont inchangés.
- **Test** : `tests/test_fix4.py`. Avec la même graine, le modèle bruité est identique bit à bit entre le chemin de la simulation et celui du runtime ; l'ancien chemin différait.
- **Portée** : la correction ne vaut que pour les runs futurs. Les 3 runs Docker v2 ne sont pas refaits et restent rapportés tels quels (`docker/RESULTATS_FIX3.md`, critères inchangés).

## Objet

Montrer que le système réel (6 agents SPADE en conteneurs : 5 agents IoT et 1 agent agrégateur, coordonnés par messages FIPA-ACL sur XMPP ; Redis protégé pour les poids ; chaîne Besu QBFT à 4 validateurs) prend les mêmes décisions que la simulation de NB07 v2 avec le même modèle, et mesurer son coût.

## Défense et modèle

- **Défense** : celle retenue par les critères pré-enregistrés de NB07 v2, lue dans `results/metrics/07v2_critere_vote_v2.json` et `07v2_critere_vote_v4.json` (`defense_vote_retenue`, vérifiée par assertion dans `docker/v2_prepare_data.py`) : `Vote_Confiance_v2`, majorité relative, sans contrôle de direction. Les votes v3 et v4 ne sont pas utilisés.
- **Modèle** : `MSCNN_BiLSTM_Attention` de `src_fl/modele.py` (229 603 paramètres) ; `docker/agent/model.py` en est une copie conforme (test d'égalité des sources et des sorties). Modèle initial : `models/main_model.pth` (SHA-256 vérifié contre `models/05_fl_config.json`), chargé en `strict=True`.

## Même protocole que la simulation

- **Code partagé, monté en lecture seule dans les conteneurs** : entraînement local, attaques, évaluation croisée, F1 (`src_fl/simulation.py`, `src_fl/attaques.py`, `src_fl/config_byzantin.json`) ; vote (`docker/agent/contracts.py`, copie aggregator identique) ; consensus, confiance, exclusion (`src_fl/defenses.VoteConfiance.decider`, appelée aussi par la simulation) ; agrégation (`weighted_aggregate` de `docker/aggregator/aggregator.py`).
- **Données** : partitions de NB05, validation locale 80/20, 15 % des données, graine de données 42, construites par le code de la simulation (`docker/v2_prepare_data.py`) ; chaque agent vérifie l'empreinte SHA-256 de ses indices contre `docker/shared_v2/manifeste.json`.
- **Entraînement** : 3 époques, lot 32, AdamW 1e-4 / 1e-4, clip 0,5 (paramètres lus dans le JSON de simulation) ; graine par agent et par round = celle de la simulation (graine + 10 000 × round + index de l'agent). Les époques et lots propres à chaque conteneur de la v1 sont supprimés. Limites CPU / mémoire des profils IoT conservées.
- **Attaquants** : lus dans le JSON de simulation de chaque scénario (graine 42).
- **Déterminisme** : 4 threads torch par conteneur (valeur de la simulation sur l'hôte) ; agents toujours traités dans l'ordre canonique de la simulation (`src_fl.partitions.CLIENTS` : ESP32, RPi_Zero, RPi_3, Jetson_Nano, Gateway), quel que soit l'ordre d'arrivée des messages.

## Scénarios (10 rounds, graine 42), choisis avant le run

Un scénario par comportement observé en simulation :

| Scénario | Comportement en simulation | JSON de simulation (SHA-256) |
|---|---|---|
| `1att_bruit_gaussien_r1` | détection puis exclusion | `b4ad1f7ca955558008716035a8d8e15542ebc7687807fa1791e0282d8ba5e8b8` |
| `2att_collusion_r1` | blocage puis reprise après exclusion (apport de la v2) | `f1778b2e61d98f86397d52d4be5bb528d846ee36656b44c623c8bd45c261c9c7` |
| `1att_sign_flip_r1` | détecté, pas exclu | `c0c7ecbe3ae2f7f32a447b167fe571b32ca2cc8a96183ca90725d711c2b7d21f` |

Fichiers : `results/byzantin_v2/runs/<scénario>__Vote_Confiance_v2__s42.json`. Les valeurs attendues (décisions, rounds de détection et d'exclusion, F1 VAL) sont lues dans ces fichiers par `docker/v2_compare_sim.py`, jamais écrites à la main. Un contrat `FLTrustRegistry` neuf est déployé pour chaque scénario.

## Protocole d'un round dans Docker

`openRound` → entraînement local et attaque éventuelle → `submitModelHash` + mise à jour signée (safetensors) → `startVotingPhase` → évaluation croisée, votes → `submitVote` + votes signés → décision locale chez chaque agent → `finalizeVoting` (contrôle on-chain = off-chain par l'agrégateur) → agrégation, F1 VAL commune → modèle global signé → recalcul et vérification de l'agrégation par chaque agent (refus en cas d'écart de hash, d'acceptés ou de poids) → bloc canonique identique chez les 5 agents → `registerGlobalModelHash` (hash du global, racine de Merkle) → `finalizeRound`. TEST une seule fois, à la fin.

## Système multi-agents SPADE / XMPP

- **Agents** : un conteneur, un JID (`<agent>@prosody`, `aggregator@prosody`) et un mot de passe propre par agent (`docker/.env`, jamais affichés ni commités). SPADE 4.1.4 (slixmpp).
- **Comportements** : chaque agent IoT a un `FSMBehaviour` à 8 états, un par étape du round : ATTENTE_ROUND → ENTRAINEMENT → PUBLICATION → EVALUATION_PAIRS → VOTE → CONSENSUS → VERIFICATION_GLOBAL → REGISTRE. L'agent agrégateur a un FSM à 6 états : OUVERTURE_ROUND → COLLECTE → CONSENSUS → AGREGATION → PUBLICATION_GLOBAL → BLOCKCHAIN. Chaque état exécute, dans un thread, la même étape que le processus local du test d'intégration du runtime v2 (`docker/fl_v2/runtime.py`). Un `CyclicBehaviour` de réception par agent, filtré par `Template` FIPA (performative + protocole + ontologie `pfe-fl-v2`).
- **Messages FIPA-ACL** (thread = round) :

| Message | Performative | Protocole | Contenu |
|---|---|---|---|
| ouverture de round | `request` | `fl-round` | round, actifs, hash du global |
| annonce de mise à jour | `inform` | `fl-update` | round, agent, hash SHA-256, clé Redis du blob, signature |
| vote | `inform` | `fl-vote` | round, votant, votes, scores, signature |
| modèle global | `inform` | `fl-global` | round, hash du global, poids, acceptés, racine de Merkle, signature de l'agrégateur |
| vérification de bloc | `inform` | `fl-block` | round, hash du bloc local, signature |
| exclusion | `inform` | `fl-exclusion` | round, agents exclus, signature de l'agrégateur |

- **Poids** : restent sur Redis protégé (safetensors) ; le message XMPP porte leur hash et leur clé ; un blob dont le hash diffère du message signé est refusé.
- **Validation d'un message ACL** : en plus des contrôles de base (signature `eth_account`, run, type, round, émetteur attendu, doublon, blob), l'expéditeur XMPP doit être le JID de l'émetteur signé, la performative et le protocole doivent correspondre au type, le thread doit être le round (vérifié à la lecture, le `Template` ne pouvant porter un thread variable). Message non signé, mal signé, rejoué, d'un expéditeur exclu ou d'un autre JID : refusé et journalisé (`rejets.jsonl`, `acl.jsonl`).
- **Présence XMPP** : l'agent agrégateur s'abonne à la présence des 5 agents et ouvre chaque round quand ils sont présents (attente bornée à 300 s, `PRESENCE_S`) ; un absent est journalisé (pas d'exclusion automatique).
- **XMPP sécurisé** : Prosody v2 (`docker/prosody_v2/`) avec TLS obligatoire, certificat signé par une autorité locale générée pour la v2 (`docker/v2_xmpp_pki.py`) ; les agents vérifient ce certificat (`verify_security=True`, autorité chargée explicitement dans le contexte TLS) ; inscription en bande fermée, comptes créés au démarrage, mots de passe hachés, pas de fédération.
- **Décisions indépendantes de l'ordre d'arrivée** : les messages sont rangés par (type, round) puis traités dans l'ordre canonique de la simulation.
- **Trace** : journal ACL par agent (`acl.jsonl` : envoyé / reçu / accepté / refusé, performative, protocole, round, expéditeur, statut de signature) ; messages et octets XMPP, octets Redis par round (`mesures.json`, `fix3_cout_rounds.csv`).

## Corrections du protocole (audit de la v1)

1. Événement `BYZANTINE_DETECTED` écrit en dur supprimé de `docker/agent/agent.py` : la détection est calculée à partir des votes (agents REJECTED par le consensus).
2. Racine de Merkle canonique : feuilles = round, bloc précédent, actifs, hash de chaque mise à jour, chaque vote, consensus, confiance, exclusions, poids, hash du modèle global ; contenu de bloc déterministe, identique chez les 5 agents, limité au round courant (journaux et mesures hors du bloc).
3. Chaque agent recalcule l'agrégation (acceptés, poids, modèle) et refuse le modèle global publié en cas d'écart.
4. `compute_consensus` à majorité fixe de `docker/agent/voter.py` et `docker/aggregator/voter.py` redirigé vers `contracts.py` (majorité relative). `FLTrustRegistry.sol` aligné : majorité ⌊votants / 2⌋ + 1 et aucune décision si moins de 2 votants éligibles (moins de 3 actifs). Décisions off-chain = on-chain testées sur une table de cas (5, 4, 3, 2 actifs) sur EVM local (`tests/test_fix3.py`).
5. Sécurité des échanges : Redis protégé par mot de passe ; poids au format safetensors (aucun pickle) ; chaque message (mise à jour, vote, ouverture, modèle global, bloc) signé avec la clé du compte Besu de l'émetteur (`eth_account`, message EIP-191) et contenant run, type et round. Message non signé, mal signé, d'un autre agent, rejoué d'un autre round, en double ou au blob altéré : refusé et journalisé (`rejets.jsonl`).
6. F1 du modèle global évalué à chaque round (VAL commune, comme la simulation) et à la fin (TEST).
7. Secrets : nouvelles clés v2 (`besu/generate_network.py`), une clé par conteneur montée en lecture seule, nouveaux mots de passe Redis et XMPP (`docker/v2_keys.py`) ; rien de secret affiché, commité ni archivé.

## Écarts déclarés

1. **Égalité numérique** : la simulation a tourné sous Windows et les conteneurs tournent sous Linux, avec les mêmes versions (torch 2.11.0, numpy 1.26.4, scikit-learn 1.8.0) et 4 threads. Le test d'intégration hors Docker (même code, Redis simulé, 2 rounds de `2att_collusion_r1`) reproduit la simulation bit à bit ; l'égalité bit à bit sous Linux n'est pas garantie : d'où la tolérance du critère (b). Un vote à la marge peut alors changer une décision : le critère (a) est rapporté tel quel.
2. **Confiance on-chain entière** (1000 = 1,0 ; ±50 / −150 ; exclusion sous 200) **contre flottante** en Python : les décisions divergent seulement si la confiance vaut exactement 0,2 (par exemple après R, A, A, R, R, R, R, R : 0,19999999999999998 en Python, 200 on-chain). Les 3 scénarios n'atteignent jamais 0,2 en simulation (vérifié par `tests/test_fix3.py`).
3. **Quorum partiel du contrat** (80 % des votes) conservé ; le runtime attend tous les votes avant `finalizeVoting`.
4. **ALIE** (variante omnisciente) non exécutée dans Docker ; absente des 3 scénarios.
5. **SPADE / XMPP** : écart supprimé par la modification SPADE / XMPP (voir en tête). Tests hors Docker : serveur XMPP `pyjabber` (installé avec SPADE) à la place de Prosody, stockage de blobs partagé sur fichiers à la place de Redis entre les processus locaux, et pas de chaîne dans le test multi-agents (le chemin on-chain est couvert par le test d'intégration du runtime v2). SPADE 4.1.4 fige `pytz==2022.1` et `packaging==26.2` : installé dans `env_v2` sans ces rétrogradations (`pip check` les signale) ; l'image Docker installe ses dépendances exactes.
6. **llm-reporter et dashboard** non lancés : la somme des limites mémoire (4 validateurs 1,5 Go, agents 6,75 Go et agrégateur 0,9 Go après le relèvement des limites mémoire, Prosody et Redis 0,25 Go ; 14 208 Mo au total) dépasse déjà la mémoire allouée par défaut à Docker Desktop (VM WSL2 = la moitié des 15,9 Go de l'hôte) ; le llm-reporter demande 4 Go de plus. Mémoire réelle mesurée pendant les runs (`docker stats`).
7. **Agents exclus** : ils ne s'entraînent plus et ne votent plus, mais suivent chaque round (messages signés, bloc) pour tenir un registre complet.
8. **Ancien runtime** (`docker/agent/agent.py`, `docker/aggregator/aggregator.py`, mode shadow) non utilisé par le runtime v2 ; seule `weighted_aggregate` est reprise de `aggregator.py`.

## Critères de validation simulation ↔ Docker (pré-enregistrés)

Évalués par `docker/v2_compare_sim.py` (`results/metrics/fix3_sim_vs_docker.csv`, une ligne par scénario × round ; `fix3_resume.json`, OK / NON par critère et par scénario) :

- **(a) Décisions identiques** au JSON de simulation à chaque round : consensus de chaque agent, confiance, exclus et nouveaux exclus ; rounds de détection et d'exclusion identiques ; 10 rounds exécutés.
- **(a') Égalité bit à bit avec la simulation Linux** (ajouté le 09/10/2026, avant les runs complets) : à chaque round, les décisions du critère (a) et le F1 VAL du modèle global (égalité exacte des flottants) sont identiques entre Docker multi-agents et `results/byzantin_v2_linux/runs/<scénario>__Vote_Confiance_v2__s42.json`. Les rounds de détection et d'exclusion sont aussi identiques, sur 10 rounds. La simulation Linux doit avoir les paramètres et les attaquants du JSON de NB07 v2. Un écart, même d'un ulp, donne NON.
- **(b) F1 VAL du modèle global** par round : écart absolu à la simulation ≤ 0,01 (à défaut, écart mesuré et expliqué).
- **(c) Vérification on-chain complète** (`docker/v2_verify_onchain.py`) : phase finalisée, racine de Merkle, hash du modèle global, hash de chaque mise à jour, votes, décisions, confiance (événements de `finalizeVoting`) et exclusions de chaque round identiques entre registres locaux et Besu ; registres des 5 agents et de l'agrégateur identiques et intègres (chaînage, Merkle et hash recalculés) ; contrôle on-chain = off-chain de l'agrégateur sans écart.
- **(e) Coordination multi-agents** : chaque round a toutes ses phases coordonnées par des messages ACL valides, d'après les journaux `acl.jsonl` : ouverture envoyée aux 5 agents, mise à jour et vote acceptés de chaque actif, modèle global envoyé aux 5, bloc accepté des 5, exclusion annoncée s'il y en a une ; chaque agent accepte l'ouverture, le global, les mises à jour et les votes de chaque actif. Aucune étape n'est déclenchée hors protocole.
- **(d) Sécurité et innocuité** : aucun message non signé ou mal signé accepté (tout message accepté est vérifié par construction ; les refus sont comptés et rapportés) ; aucun honnête exclu.

Si un critère échoue, il est rapporté tel quel avec sa cause ; rien n'est ajusté après coup.

## Mesures de coût

`results/metrics/fix3_cout_blockchain.csv` (par scénario, round et type de transaction : nombre exact de transactions, gas moyen et total d'après les reçus, temps d'inclusion envoi → reçu moyen et maximal, octets de calldata ; les lectures ne sont pas comptées), `fix3_cout_rounds.csv` (temps du round, temps passé dans la blockchain côté agrégateur et sa part, temps moyen de signature et de vérification, octets échangés : mises à jour, votes, modèle global, blocs), `fix3_memoire_conteneurs.csv` (mémoire maximale par conteneur, `docker stats` toutes les 15 s). Réseau : 4 validateurs QBFT, f = 1 toléré (n ≥ 3f + 1), période de bloc 2 s.

## Isolation

Projets `pfe-v2-besu` et `pfe-v2-fix3`, conteneurs `v2-*`, réseaux `pfe-v2-besu-net` (10.78.0.0/24) et `pfe-v2-fix3-net`, ports 18545 / 30313 (Besu) et 127.0.0.1:16379 (Redis), 127.0.0.1:15222 (XMPP, conteneur v2-prosody). Aucun conteneur, réseau, volume ou port de la v1 n'est arrêté, modifié ni réutilisé.
