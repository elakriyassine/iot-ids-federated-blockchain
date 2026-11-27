# demo_lab — notes techniques

Console Streamlit en 2 pages (« Centre de détection », « Système fédéré en production »), décrite dans
[`README.md`](README.md).

## Principes

- **Lecture seule.** La console lit les résultats du projet (`results/`, `config/`, `docker/output/run_<scénario>/`)
  et la chaîne Besu v2 ; elle n'écrit aucun résultat et n'envoie aucune transaction.
- **Une seule implémentation.** Détection, explication (SHAP, attention, occlusion), vote et confiance appellent le
  code de `src_fl/` et les contrats de `docker/agent/contracts.py` ; aucune règle n'est réécrite dans la console.
- **Provenance.** Chaque bloc indique sa source (fichier du run, calcul à l'instant, lecture on-chain) dans une
  info-bulle « ⓘ provenance ».
- **Repli explicite.** Si le serveur LLM v2 ne répond pas, le rapport à gabarits v2 est affiché comme tel.

## Validation

```powershell
C:\PFE_IOT\env_v2\Scripts\python.exe -B -m unittest discover -s demo_lab/tests -v
C:\PFE_IOT\env_v2\Scripts\python.exe -B demo_lab\check_demo_lab.py --besu offline
```
