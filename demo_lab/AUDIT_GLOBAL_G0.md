# demo_lab — contrôles automatiques

`demo_lab/check_demo_lab.py` vérifie la console sans rien écrire :

- **A. Intégrité du projet** : état git, empreintes des fichiers de `dashboard/` et `demo_soc/`, artefacts présents.
- **B. Analyse statique** : imports autorisés, aucune valeur de résultat ni règle de confiance écrite en dur,
  aucune source interdite nommée.
- **C. Console** : rendu des 2 pages (Streamlit AppTest), valeurs lues dans les fichiers du run, thèmes et contraste.
- **D. Démonstration guidée** : parcours complet en 10 étapes.
- **E. Sécurité et état final** : aucun fichier interdit ouvert, sous-processus et connexions réseau limités
  (127.0.0.1), aucun fichier modifié pendant le contrôle.

```powershell
C:\PFE_IOT\env_v2\Scripts\python.exe -B demo_lab\check_demo_lab.py --besu offline   # chaîne arrêtée
C:\PFE_IOT\env_v2\Scripts\python.exe -B demo_lab\check_demo_lab.py --besu live      # chaîne v2 lancée
```
