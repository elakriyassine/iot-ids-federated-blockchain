# Lancement manuel de la console SOC (v2)

Mêmes étapes que `demo\lancer_demo.ps1`, à la main. Une fenêtre PowerShell par service. Uniquement la v2 : jamais
`docker compose up`, `rm` ou `down`, jamais les conteneurs `besu-validator-*` de la v1.

## 1. Docker Desktop
Démarrer Docker Desktop et attendre « Engine running ». Vérification :
```powershell
docker ps -a --filter "name=^v2-besu-validator-" --format "{{.Names}} {{.Status}}"
```

## 2. Les 4 validateurs Besu v2
```powershell
docker start v2-besu-validator-1 v2-besu-validator-2 v2-besu-validator-3 v2-besu-validator-4
```
Redis (`v2-fix3-redis`) et Prosody (`v2-prosody`) ne sont pas nécessaires à la console.

## 3. Santé de la chaîne
```powershell
cd C:\PFE_IOT\pfe_iot_v2\docker
$env:PYTHONDONTWRITEBYTECODE = '1'
C:\PFE_IOT\env_v2\Scripts\python.exe -B v2_verify_onchain.py --sante
```
Code de sortie 0 : chaîne prête. Sinon, relancer la commande 10 s plus tard (la chaîne met jusqu'à 2 minutes à
produire des blocs après le démarrage).

## 4. Fenêtre 1 — serveur LLM v2 (env_llm, port 18504)
```powershell
cd C:\PFE_IOT\pfe_iot_v2
$env:PYTHONDONTWRITEBYTECODE = '1'; $env:HF_HUB_OFFLINE = '1'
C:\PFE_IOT\env_llm\Scripts\python.exe -B demo_lab\llm_server\server.py --modele v2_rev3
```
Prêt quand la fenêtre affiche :
```
[llm_server] loading LLM v2 (TinyLlama + LoRA FIX 4c, GGUF Q8_0, llama.cpp, offline)...
[llm_server] <description du modèle>
[llm_server] GGUF …… · adapter …… · provenance ok · ready in … s · http://127.0.0.1:18504/health
```
Vérification depuis une autre fenêtre : `Invoke-RestMethod http://127.0.0.1:18504/health` (champ `modele` = `v2_rev3`).
Laisser cette fenêtre ouverte.

## 5. Fenêtre 2 — console Streamlit (env_v2, port 18503)
```powershell
cd C:\PFE_IOT\pfe_iot_v2\demo_lab
$env:PYTHONDONTWRITEBYTECODE = '1'
C:\PFE_IOT\env_v2\Scripts\python.exe -B -m streamlit run app.py --server.port 18503 --server.address 127.0.0.1
```
Ouvrir **http://127.0.0.1:18503** dans le navigateur. Laisser cette fenêtre ouverte.

## 6. Contrôle (facultatif, 1 à 3 min)
```powershell
cd C:\PFE_IOT\pfe_iot_v2
C:\PFE_IOT\env_v2\Scripts\python.exe -B demo_lab\check_demo_lab.py --besu live --rapide
```
Attendu : `RESULT: 17/17 PASS` (le contrôle 1 demande un dépôt commité, sans modification en cours).

## 7. Arrêt
Ctrl + C dans la fenêtre 2 (console), puis dans la fenêtre 1 (serveur LLM v2), puis :
```powershell
docker stop v2-besu-validator-1 v2-besu-validator-2 v2-besu-validator-3 v2-besu-validator-4
```
