# FL-IDS-IoT SOC Dashboard

Dashboard Streamlit clair pour la detection d'intrusions IoT, le Federated
Learning, la defense Byzantine, l'audit blockchain, XAI et les rapports LLM.

## Installation

```powershell
cd C:\PFE_IOT\pfe_iot_v2\dashboard
pip install -r requirements.txt
```

## Lancement

```powershell
streamlit run app.py --server.port 18501
```

Puis ouvrir <http://localhost:18501>.

## Modes

- **Demo Guidee** : visite en 8 etapes.
- **Mode Libre** : poste SOC complet sur une page scrollable.

Les metriques ne sont pas embarquees dans le code : elles sont chargees depuis
les artefacts existants de `results/`, `models/` et `data/processed/`. Une source
absente est signalee par `N/D` sans bloquer les autres composants.

## v2

- Page **« Système v2 »** (`pages/3_Systeme_v2.py`, page commune `demo_soc/components/v2_page.py`) : modèle de la
  démo, explication de l'instance affichée, rapport d'incident choisi par `rapport_demo`, rejeu d'un round d'un run
  Docker v2, vérification hors ligne puis sur la chaîne v2.
- Les pages FL Security et Intelligence rejouent le run Docker v1 (historique) ; un bandeau le signale.
- Paramètres du protocole lus dans `src_fl/config_byzantin.json` (`protocole_agents`) ; `docker/.env` n'est plus lu.
- Lecteur on-chain : interpréteur `C:\PFE_IOT\env_v2`, contrat épinglé de chacun des 3 runs Docker v2, port `18545`.
- Lancement : `C:\PFE_IOT\env_v2\Scripts\python.exe -B -m streamlit run app.py --server.port 18501 --server.address 127.0.0.1`
  (depuis `dashboard\`).
