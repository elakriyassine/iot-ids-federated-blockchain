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
