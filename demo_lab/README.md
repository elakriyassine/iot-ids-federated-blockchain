# demo_lab — console SOC de soutenance (v2)

Console Streamlit en 2 pages, entièrement v2 : détection d'intrusions IoT et système fédéré réel avec sa preuve blockchain. Thème sombre par défaut, thème clair au bouton. `dashboard/` et `demo_soc/` sont importés en lecture seule ; ce sont des interfaces complémentaires.

## Lancement

```powershell
powershell -ExecutionPolicy Bypass -File C:\PFE_IOT\pfe_iot_v2\demo\lancer_demo.ps1
powershell -ExecutionPolicy Bypass -File C:\PFE_IOT\pfe_iot_v2\demo\arreter_demo.ps1     # arrêt
```

Lancement à la main, une fenêtre par service : [`demo/LANCEMENT_MANUEL.md`](../demo/LANCEMENT_MANUEL.md).

`lancer_demo.ps1` : `docker start` des conteneurs v2 existants (4 validateurs Besu requis ; Redis et Prosody optionnels, non requis
par la console qui montre le déploiement depuis les fichiers du run ; jamais `up`,
`rm`, `down`, jamais la v1), santé de la chaîne, serveur LLM v2 (`/health`), SHA du modèle, puis
`check_demo_lab.py --besu live --rapide`. « Système prêt ✓ » et la console (127.0.0.1:18503) seulement si tout est vert ;
sinon la commande à relancer est affichée et la console n'est pas ouverte.

## Pages

| page | contenu | source |
|---|---|---|
| Centre de détection | s'ouvre au repos. Flux : ▶ / ⏸, attaque à injecter (familles de la règle F1 et 33 classes d'attaque), taille de l'attaque de 1 à 30 fenêtres, « ☣ Injecter » ; 5 chiffres ; trafic des 30 dernières secondes et alertes par famille ; toutes les alertes, la plus récente en haut, la première de l'injection s'épingle seule ; enquête : Détection, Explication (SHAP top 10, occlusion), Rapport (LLM v2 section par section, gabarit v2 si son serveur ne répond pas) | fenêtres TEST de CICIoT2023 ; familles de `config/playbooks.json` ; famille injectée : classes au F1 TEST ≥ 0,95 et ≥ 20 fenêtres (`core/traffic.py`) |
| Système fédéré en production | s'ouvre au repos. Pilotage : « ▶ Lancer en automatique », « ⏭ Lancer round par round », « ■ Arrêter », « Historique », 5 services ; bandeau du run ; 5 tuiles ; 7 phases et frise ; scores F1 macro et ACC, carte de chaleur de la confiance, 5 cartes d'agents ; évaluation croisée et consensus d'un round ; réseau avec les transferts de la phase réelle ; blocs, bloc sélectionné, falsification sur une copie ; 3 journaux | fichiers du run, contrat, conteneurs (`core/live_system.py`, `core/run_view.py`) |

Le F1 pondéré n'est pas affiché : le runtime ne le calcule pas (`src_fl/simulation.metriques`).

Menu « ⋯ » de l'en-tête : modèle (F1, SHA), « 🎬 Démonstration guidée » (10 étapes, au plus 4 min), « 🔄 Réinitialiser le système » (aucun fichier, résultat ni service touché), légende de provenance. Chaque section : une info-bulle « ⓘ provenance ». Zones vivantes en `st.fragment`, ressources en `st.cache_resource`. Polices locales (`static/fonts`, IBM Plex, licence OFL) : aucune ressource externe. Erreurs inattendues : `demo_lab/logs/console.log` (ignoré par git), jamais affichées.

### Round par round

`demo\lancer_systeme_reel.ps1 -RoundParRound` pose le fichier `round_par_round` dans le dossier de l'agrégateur du run. L'agrégateur attend alors, avant `openRound` de chaque round à partir du 2e, le fichier `continuer_R<r>` (ou `continuer_tous`), écrit par la console ; la pause est bornée à 3000 s, sous l'attente de 3600 s des agents. Sans ce fichier, rien d'autre que ce test : le mode automatique ne change pas (`docker/fl_v2/runtime.py`, `tests/test_fix14_pause.py`).

## Validation

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
C:\PFE_IOT\env_v2\Scripts\python.exe -B -m unittest discover -s demo_lab/tests -v
C:\PFE_IOT\env_v2\Scripts\python.exe -B demo_lab\check_demo_lab.py --besu live       # chaîne v2 lancée, après le commit
C:\PFE_IOT\env_v2\Scripts\python.exe -B demo_lab\check_demo_lab.py --besu offline    # chaîne arrêtée
```

## Structure

- `app.py` : thème, navigation, en-tête, bandeau du guide, garde-fou des pages.
- `views/` : `p1_detection.py`, `p3_preuve.py`.
- `core/` : `live_system.py`, `live_chain.py`, `live_docker.py` (observateur des runs réels), `run_view.py` (ce que la page 2 affiche, sans HTML), `live_launch.py`, `traffic.py`, `tamper_v2.py`, `chain_live.py`, `llm_stream.py`, `report_v2.py`, `v2_results.py`, `resources.py`, `guide.py`, `state.py`, `safe.py`, `llm_client.py`, `occlusion.py`, `run_verdict.py`.
- `ui/` : `theme.py` (les 2 palettes, contraste), `shell.py` (en-tête, guide), `run_html.py` (page 2), `detect_html.py` (page 1), `style.py` (formats de nombres), `console.py` (ⓘ provenance, explication) ; dessin : `assets/lab.css`, `assets/fonts.css`.
- `llm_server/` : serveur LLM (env_llm) ; `--modele v2_rev3` sert `/rapport_v2` et `/rapport_v2_flux`.
- `tests/` : `test_p1.py`, `test_p3.py`, `test_console.py`, `test_live_system.py`, `test_v2.py`, `test_llm.py`, `test_checker.py`, `test_scripts*.py`, `test_preuve_registre.py`.
