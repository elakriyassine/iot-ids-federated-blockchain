# Guide du run Docker v2 (système multi-agents SPADE / XMPP, Docker + Besu, v2)

Toutes les commandes se lancent dans PowerShell, depuis `C:\PFE_IOT\pfe_iot_v2\docker`. Elles ne visent que les ressources de la v2 (`pfe-v2-besu`, `pfe-v2-fix3`, conteneurs `v2-*`). **Ne jamais arrêter, modifier ni réutiliser les conteneurs, réseaux, volumes ou ports de la v1** (`besu-validator-*`, `docker_*`, 8545, 6379, 5222, 8501-8504), ni lancer `docker system prune`.

## 0. Avant de commencer

1. Commiter `docker/PROTOCOLE_FIX3.md` et le code **avant** le premier run. Ordre : run de fumée (§ 2), simulation Linux (§ 3), 3 runs complets (§ 4), vérification (§ 5).
2. Mémoire : la pile utilise environ 5,5 à 6,5 Go réels (4 validateurs Besu, 6 agents SPADE, Prosody, Redis ; SPADE ajoute environ 50 Mo par agent) ; la somme des limites vaut 14 208 Mo (plafonds : agents relevés à au moins 1,5 fois leur pic mesuré, voir le protocole).
   - `docker info --format "{{.MemTotal}}"` : mémoire de la VM Docker (par défaut la moitié des 15,9 Go de l'hôte) ;
   - `docker stats --no-stream` : mémoire déjà occupée (dont la v1 si elle tourne).
   Si la mémoire libre de la VM est inférieure à environ 6,5 Go, ne pas lancer : libérer de la mémoire (fermer des applications ; arrêter la v1 relève de ta décision, jamais des scripts).
3. Le premier lancement télécharge l'image Besu (si absente) et construit les images du runtime (torch CPU et SPADE, environ 5 à 10 min) et de Prosody v2.

## 1. Initialisation (une fois, environ 10 à 15 min)

```powershell
.\v2_besu_init.ps1
```

Étapes :

- nouvelles clés et genesis v2 (`besu\generate_network.py --force-reset`, seulement si `besu\validator1\key` est absent ; remplace `genesis.json` et `network_config.json`, publics, hérités de la v1) ;
- clés d'exécution par conteneur et `.env` (`v2_keys.py`) : mot de passe Redis et **un mot de passe XMPP par agent** (`XMPP_PASSWORD_ESP32` … `XMPP_PASSWORD_AGGREGATOR`), aucun secret affiché ;
- **autorité de certification XMPP v2** et certificat TLS de Prosody pour l'hôte `prosody` (`v2_xmpp_pki.py`, dossier `xmpp_pki\`, ignoré par git, conservé s'il existe) ;
- démarrage des 4 validateurs, contrôle de santé (blocs produits, 4 validateurs, f = 1) ;
- données `shared_v2`, images `pfe-v2-fix3-runtime` (SPADE 4.1.4) et `pfe-v2-prosody-fix3`.

Les **comptes XMPP** sont créés par Prosody lui-même à chaque démarrage (`prosody_v2\entree.sh`, inscription en bande fermée) ; le healthcheck de `v2-prosody` ne passe qu'après leur création.

À vérifier : la dernière ligne `OK - chaine v2 prete`, et `docker ps --filter "name=^v2-besu-validator-"` liste 4 conteneurs.

## 2. Run de fumée (avant les runs complets, environ 5 à 8 min)

```powershell
.\v2_run_scenario.ps1 2att_collusion_r1 -Rounds 2
```

Sorties dans `output\run_2att_collusion_r1_fumee\` (ignorées par la comparaison finale). À vérifier :

- `codes_sortie.json` : code 0 et `oom=false` pour les 6 agents (un `oom=true` impose de relever la limite mémoire de cet agent dans `docker-compose-fix3.yml` avant les runs complets, écart à déclarer) ;
- `compose.log` : `6 comptes XMPP crees` (Prosody), puis pour chaque agent `agent SPADE ...@prosody connecte (TLS verifie)` ;
- `aggregateur\journal.log` : 2 rounds, `blocs divergents=[]`, `onchain={'verifie': True, 'ecarts': []}`, une ligne `presence XMPP : <agent>@prosody disponible` pour chacun des 5 agents et aucune ligne `presence XMPP : absents` (le run de fumée échoue sinon : `PRESENCE_OBLIGATOIRE=1`) ;
- `*\journal.log` : une ligne `torch ... | threads 4 ...` par agent (configuration numérique du conteneur) ;
- la ligne `OK - presence XMPP : 5 agents detectes disponibles a l'ouverture de chacun des 2 round(s)` (`v2_controle_presence.py` ; des lignes `indisponible` après le dernier round sont les déconnexions de fin de run) ;
- la ligne `OK - 2att_collusion_r1 : 2/2 rounds conformes on-chain`.

## 3. Simulation de référence sous Linux (après le run de fumée, avant les runs complets, environ 15 à 25 min)

```powershell
.\v2_sim_linux.ps1
```

Exécute `src_fl\simulation.py` (NB07 v2 : `Vote_Confiance_v2`, graine 42, mêmes paramètres et données) pour les 3 scénarios dans l'image des agents (`pfe-v2-fix3-runtime` : même torch, 4 threads). Le conteneur `v2-sim-linux` tourne sans réseau, avec le code et les données en lecture seule ; Besu n'est pas nécessaire. Sert au critère (a') : égalité bit à bit entre Docker et la simulation sous Linux. **Durée** : environ 15 à 25 min, sur la base des rounds de NB07 v2 sur cet hôte (29 à 34 s chacun, 4 threads) : 3 × 10 rounds, plus environ 1 min de chargement et le TEST de chaque scénario. Si le run est interrompu, relancer la même commande : les scénarios terminés sont relus et le scénario en cours reprend au dernier round terminé.

Sorties dans `results\byzantin_v2_linux\`, jamais dans `results\byzantin_v2\` (NB07 v2, lecture seule). À vérifier :

- `v2-sim-linux : 0 oom=false` ;
- `journal.log` : une ligne `torch 2.11.0+cpu | threads 4 (interop 1) | ... | linux`, puis `donnees et modele de depart de NB07 v2 verifies contre shared_v2` ;
- `runs\<scenario>__Vote_Confiance_v2__s42.json` pour les 3 scénarios (10 rounds chacun) et `environnement.json`.

## 4. Les 3 scénarios complets (l'un après l'autre)

```powershell
.\v2_run_scenario.ps1 1att_bruit_gaussien_r1
.\v2_run_scenario.ps1 2att_collusion_r1
.\v2_run_scenario.ps1 1att_sign_flip_r1
```

Chaque run : contrat neuf, Prosody et 6 agents SPADE, 10 rounds, suivi toutes les 15 s (dernière ligne du journal de l'agrégateur), arrêt du projet `pfe-v2-fix3`, vérification on-chain. **Durée estimée : 25 à 40 min par scénario** (un round ≈ 2,5 à 4 min : entraînement de l'ESP32 et du RPi Zero limités à 0,25 CPU ≈ 100 à 180 s, F1 VAL ≈ 15 s, transactions ≈ 30 à 40 s avec des blocs de 2 s ; XMPP ajoute moins d'une seconde par round, plus 2 s d'attente de présence au round 1) ; un peu moins quand des agents sont exclus.

À vérifier après chaque scénario, dans `output\run_<scenario>\` :

- `codes_sortie.json` : code 0 et `oom=false` pour les 6 agents ;
- `aggregateur\resultat.json` présent (10 rounds dans `historique`) ;
- la ligne `OK - <scenario> : 10/10 rounds conformes on-chain ; registres identiques=True, integres=True` ;
- `aggregateur\journal.log` : `blocs divergents=[]` et `onchain={'verifie': True, 'ecarts': []}` à chaque round ;
- **présence** : aucune ligne `presence XMPP : absents` dans `aggregateur\journal.log` (champ `presence` de `historique.json`) ;
- **journaux ACL** (`<agent>\acl.jsonl`) : pour chaque round, l'agrégateur a `envoye` ouverture et global aux 5 agents, `accepte` une mise à jour et un vote par actif et un bloc par agent ; chaque agent a `accepte` l'ouverture et le global de l'agrégateur ; la ligne `messages ACL refuses : 0` en fin de run (un refus serait détaillé dans `*\rejets.jsonl` avec sa raison).

## 5. Vérification, comparaison et coûts (après les 3 scénarios, quelques secondes)

```powershell
.\v2_verify_onchain.ps1
```

Revérifie les 3 scénarios sur la chaîne puis lance `v2_compare_sim.py` : `results\metrics\fix3_sim_vs_docker.csv` (dont la colonne `phases_acl`), `fix3_cout_blockchain.csv`, `fix3_cout_rounds.csv` (dont messages XMPP, octets XMPP, octets Redis), `fix3_memoire_conteneurs.csv`, `fix3_resume.json` (OK / NON pour les critères (a), (a'), (b), (c), (d) et (e) du protocole). Dans `fix3_sim_vs_docker.csv`, les colonnes `*_linux` portent sur (a') et les autres sur NB07 v2, sous Windows. Un critère NON est rapporté tel quel, avec sa cause.

## Arrêter proprement

- Pendant un run : Ctrl+C dans la fenêtre du script, puis `docker compose -p pfe-v2-fix3 down` (arrête seulement `v2-fix3-*` et `v2-prosody`).
- Après les runs : `docker compose -f besu\docker-compose-besu.yml --env-file besu\.env stop` (validateurs v2 arrêtés, données conservées dans `besu\validator*\data`). Ne pas utiliser `down -v` ni `docker system prune`.

## Reprendre après une interruption

Un scénario ne se reprend pas en cours de route (rounds déjà gravés on-chain, état des agents en mémoire) : relancer `.\v2_run_scenario.ps1 <scenario>` (avec `-Rounds 2` pour le run de fumée). L'ancien dossier est conservé sous `<dossier>_interrompu_<date>` et un contrat neuf est déployé ; Prosody redémarre et recrée les comptes. Si les validateurs ont été arrêtés : `docker compose -f besu\docker-compose-besu.yml --env-file besu\.env up -d`, puis `C:\PFE_IOT\env_v2\Scripts\python.exe -B v2_verify_onchain.py --sante`.

## Ce qui n'est jamais commité

`docker\.env`, `besu\.env`, `besu\secrets\`, `besu\runtime_keys\`, `besu\validator*\key` et `data\`, `xmpp_pki\` (autorité et clé TLS), `shared_v2\` (données dérivées, régénérées par `v2_prepare_data.py`). Les résultats à commiter sont listés dans `docker/RESULTATS_FIX3.md`.

<!-- FIX4b:debut (section generee par docs/generer_docs.py) -->
## 6. NB09 v2 et démos de la v2

Commandes PowerShell depuis `C:\PFE_IOT\pfe_iot_v2`. Les démos lisent les runs Docker v2 sans les modifier et n'envoient aucune transaction.

### NB09 v2 (vérification des runs)

```powershell
C:\PFE_IOT\env_v2\Scripts\python.exe -m jupyter nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=-1 --ExecutePreprocessor.kernel_name=env_v2 notebooks\09_fl_chain_mas_v2.ipynb
python -B docs\generer_docs.py
python -B docs\verifier_chiffres.py
```

Sorties : `results/metrics/09v2_*` et `results/figures/09v2_*`. Si la chaîne v2 tourne, le contrat de chaque run est aussi lu.

### Serveur LLM v2 (facultatif, lancé à la main)

```powershell
& .\demo_lab\llm_server\start_llm.ps1 --modele v2_rev3
Invoke-RestMethod http://127.0.0.1:18504/health
```

Le serveur vérifie le GGUF contre `config/llm_v2_provenance.json` avant d'ouvrir le port. Sans ce serveur, les démos affichent le rapport à gabarits, présenté comme tel.

### Démos (hors ligne)

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
Set-Location dashboard; C:\PFE_IOT\env_v2\Scripts\python.exe -B -m streamlit run app.py --server.port 18501 --server.address 127.0.0.1
Set-Location demo_soc;  C:\PFE_IOT\env_v2\Scripts\python.exe -B -m streamlit run app.py --server.port 18502 --server.address 127.0.0.1
Set-Location demo_lab;  C:\PFE_IOT\env_v2\Scripts\python.exe -B -m streamlit run app.py --server.port 18503 --server.address 127.0.0.1
```

Lancer une application par fenêtre, chaque fois depuis la racine. Ouvrir ensuite `http://127.0.0.1:18501`, `http://127.0.0.1:18502` ou `http://127.0.0.1:18503`, page « Système v2 ». Sans chaîne, « Verify on Blockchain » affiche « NON CONFIRMÉ ».

### Démos avec la chaîne v2

```powershell
docker compose -f docker\besu\docker-compose-besu.yml --env-file docker\besu\.env up -d
C:\PFE_IOT\env_v2\Scripts\python.exe -B docker\v2_verify_onchain.py --sante
```

Lancer ensuite les démos comme ci-dessus. La lecture n'est concluante que si la chaîne a gardé son état depuis les runs Docker v2 ; sinon le lecteur répond « no contract code », et le résultat est « NON CONFIRMÉ ».

### Contrôles

```powershell
C:\PFE_IOT\env_v2\Scripts\python.exe -B demo_lab\check_demo_lab.py --besu offline
C:\PFE_IOT\env_v2\Scripts\python.exe -B demo_lab\check_demo_lab.py --besu live
```

Le checker n'accepte que deux états git, « commité, propre » ou « avant commit » ; il est à lancer après le commit.
<!-- FIX4b:fin -->
