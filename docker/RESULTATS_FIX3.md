# Résultats — Docker multi-agents + Besu, comparés à la simulation

*Runs du 09/10/2026, graine 42, `Vote_Confiance_v2`, 10 rounds. Critères pré-enregistrés de `docker/PROTOCOLE_FIX3.md`, appliqués sans ajustement par `docker/v2_compare_sim.py` (`results/metrics/fix3_resume.json`).*

Références de comparaison :

- **NB07** : `results/byzantin_v2/runs/`, simulation sous Windows ; critères (a) et (b).
- **Sim Linux** : `results/byzantin_v2_linux/runs/`, même code dans l'image des agents (torch 2.11.0+cpu, 4 threads, AVX2), 20,8 min ; critère (a').

## Critères

| Critère | `1att_bruit_gaussien_r1` | `2att_collusion_r1` | `1att_sign_flip_r1` |
|---|---|---|---|
| (a) décisions = NB07 | OK | OK | **NON** (R4, R5, R10) |
| (a') décisions et F1 VAL = sim Linux, bit à bit | **NON** (F1 VAL dès R2) | OK | OK |
| (b) écart F1 VAL à NB07 ≤ 0,01 | **NON** (max 0,030, R6) | OK (max 0,0057) | **NON** (max 0,117, R4) |
| (c) on-chain = registres, registres identiques et intègres | OK (10/10) | OK (10/10) | OK (10/10) |
| (d) aucun message non signé accepté, aucun honnête exclu | OK (0 refus, 0 honnête exclu) | OK | OK |
| (e) phases coordonnées par messages ACL valides | OK | OK | OK |

Les 6 conteneurs ont un code de sortie 0 et `oom=false` dans les 3 runs. Aucun agent absent (présence XMPP), aucun bloc divergent, aucun écart on-chain / off-chain.

## Détection, exclusion, F1 finaux

| Scénario | Source | Détection | Exclusion | F1 VAL R10 | F1 TEST |
|---|---|---|---|---|---|
| bruit gaussien (Gateway) | Docker | R1 | Gateway R6 | 0,7823 | 0,7759 |
| | sim Linux | R1 | Gateway R6 | 0,7861 | 0,7603 |
| | NB07 | R1 | Gateway R6 | 0,8112 | 0,7768 |
| collusion (RPi_Zero, Gateway) | Docker | R2 | les deux R7 | 0,7493 | 0,7891 |
| | sim Linux | R2 | les deux R7 | 0,7493 | 0,7891 |
| | NB07 | R2 | les deux R7 | 0,7497 | 0,7939 |
| sign-flip (Gateway) | Docker | — | — | 0,7970 | 0,7591 |
| | sim Linux | — | — | 0,7970 | 0,7591 |
| | NB07 | R10 | — | 0,7906 | 0,7661 |

## Causes des NON

**1. `1att_sign_flip_r1`, (a) et (b) : effet numérique de plateforme (Windows / Linux).**

- Docker est identique bit à bit à la sim Linux sur les 10 rounds : décisions, 25 scores par round, F1 VAL.
- Les F1 VAL de Docker et de NB07 diffèrent dès R1 (0,7665 contre 0,7667), sans changer les décisions jusqu'à R3. C'est l'écart Linux / Windows déjà constaté au run de fumée (écart déclaré 1), amplifié par le sign-flip ×5.
- Les scores des votants sur le modèle de Gateway (0,15 à 0,71) restent à la marge des seuils de vote, qui sont des fractions du F1 propre de chaque votant. Le consensus sur Gateway diffère donc :
  - R4 : ABSTAIN pour NB07, ACCEPTED pour Docker (F1 VAL 0,8315 contre 0,7142, d'où l'écart max de 0,117) ;
  - R5 : décisions inversées ;
  - R10 : REJECTED pour NB07 (confiance 0,85, détection en R10), ABSTAIN pour Docker (pas de détection).
- Aucun honnête n'est touché.

**2. `1att_bruit_gaussien_r1`, (a') et (b) : deux écarts du runtime Docker, sans effet sur les décisions.**

- **Bruit tiré dans un autre ordre (écart d'implémentation).**
  - `attaques.bruit_gaussien` tire `randn` tenseur par tenseur, dans l'ordre des clés du state_dict.
  - Dans Docker, le modèle global de l'agent vient d'un blob safetensors, donc dans l'ordre des clés du fichier (`bilstm.bias_hh_l0_reverse`, `fc2.weight`…). Dans la simulation, il suit l'ordre du module (`c3.weight`, `c3.bias`…).
  - Avec la même graine, le bruit est donc réparti autrement : même loi, autre réalisation. Vérifié sur l'hôte : les deux ordres donnent deux modèles bruités différents.
  - Effet en R1 : seuls les scores portant sur le modèle de Gateway diffèrent de la sim Linux (0,007 à 0,015).
  - Gateway est REJECTED à chaque round et exclu en R6, dans les deux cas : le bruit n'entre jamais dans l'agrégation.
- **Mise à jour d'un honnête non reproductible (non-déterminisme d'exécution).**
  - En R1, l'entraînement d'un agent honnête ne dépend que du modèle initial, de la graine et de ses données, qui sont identiques dans tous les scénarios.
  - Le hash de la mise à jour de RPi_3 vaut `c32c86a9…` dans les 4 autres runs (collusion, sign-flip, 2 runs de fumée), mais `28554089…` dans le run bruit gaussien.
  - Le même phénomène touche Gateway dans le 2e run de fumée (`07911fc6…` au lieu de `0e5fe167…`, avant sign-flip).
  - Bilan : 2 entraînements sur 25 en R1, à entrées identiques, ont donné un autre résultat. ESP32 et Jetson_Nano sont restés stables.
  - Configuration torch identique (4 threads, 1 inter-op, MKL, oneDNN). Processeur i7-8550U, non hybride. Mécanisme non identifié.
  - Le global R1 de Docker diffère donc légèrement de celui de la sim Linux, avec un F1 VAL R1 identique (les prédictions ne changent pas). L'écart devient visible en R2 (modèle de RPi_Zero, F1 VAL 0,8115 contre 0,8116), puis s'étend à tous les modèles en R3.
- Les décisions restent identiques à la sim Linux et à NB07 sur les 10 rounds.
- L'écart à NB07 (max 0,030) est du même ordre que celui de la sim Linux à NB07 (0,040) : il est dominé par l'écart de plateforme.

**Bug ou plateforme ?**

- **Aucun NON ne vient d'une erreur de protocole :** décisions, vote, confiance, agrégation, signatures, registres et chaîne sont conformes ((c), (d), (e) OK partout ; (a') OK pour 2 scénarios sur 3).
- **(a) et (b) du sign-flip, (b) du bruit gaussien :** effet de plateforme Windows / Linux.
- **(a') du bruit gaussien :** deux écarts du runtime Docker, sans effet sur les décisions ici.
  - L'ordre de tirage du bruit est un écart de reproduction du runtime par rapport à la simulation : il touche uniquement le modèle envoyé par l'attaquant gaussien.
  - La mise à jour non reproductible de RPi_3 est un non-déterminisme d'exécution, sans lien avec l'attaque.

## Coûts

**Transactions (3 runs, 30 rounds)** — `fix3_cout_blockchain.csv`, gas lu dans les reçus, 0 revert

| Type | Nombre | Gas moyen | Inclusion moyenne (max), s |
|---|---|---|---|
| `openRound` | 30 | 256 390 | 7,64 (8,35) |
| `submitModelHash` | 140 | 76 204 | 4,21 (7,97) |
| `startVotingPhase` | 30 | 68 200 | 7,89 (8,32) |
| `submitVote` | 526 | 92 685 | 7,98 (11,80) |
| `finalizeVoting` | 30 | 308 333 | 8,02 (8,72) |
| `registerGlobalModelHash` | 30 | 77 047 | 3,12 (7,95) |
| `finalizeRound` | 30 | 30 457 | 7,98 (8,04) |

Gas total par run : 26,4 M (bruit gaussien), 25,2 M (collusion), 30,0 M (sign-flip). Le nombre de transactions par run (264, 252, 300) diminue avec les exclusions.

**Rounds (moyennes par round)** — `fix3_cout_rounds.csv`

| Scénario | Durée du round | Blockchain (agrégateur) | Messages XMPP | Octets XMPP | Octets Redis |
|---|---|---|---|---|---|
| bruit gaussien | 202 s (177–280) | 33,2 s (17 %) | 62 | 31 444 | 5,16 Mo |
| collusion | 203 s (176–232) | 35,2 s (18 %) | 60 | 29 610 | 4,97 Mo |
| sign-flip | 188 s (184–202) | 35,8 s (19 %) | 65 | 33 328 | 5,52 Mo |

- Signature EIP-191 : 7,6 à 10,8 ms en moyenne ; vérification : 12,9 à 17,3 ms.
- Un modèle global : 0,92 Mo (safetensors). Les poids passent par Redis, XMPP ne porte que les hash et les clés.

**Mémoire maximale par conteneur** (Mio, `docker stats` toutes les 15 s) — `fix3_memoire_conteneurs.csv`

| Conteneur | bruit gaussien | collusion | sign-flip | Limite |
|---|---|---|---|---|
| agrégateur | 466 | 476 | 467 | 896 |
| ESP32 | 415 | 419 | 417 | 800 |
| RPi_Zero | 403 | 404 | 411 | 800 |
| RPi_3 | 410 | 405 | 424 | 1 088 |
| Jetson_Nano | 402 | 402 | 402 | 2 112 |
| Gateway | 338 | 404 | 403 | 2 112 |
| validateurs Besu (×4) | 499–542 | 515–548 | 514–594 | 1 536 |
| Redis / Prosody | 10 / 5 | 11 / 5 | 11 / 5 | 128 / 128 |
