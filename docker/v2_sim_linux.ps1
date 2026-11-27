# Simulation de reference sous Linux (critere (a') de docker\PROTOCOLE_FIX3.md) : src_fl\simulation.py
# (Vote_Confiance_v2, graine 42, parametres de NB07 v2) dans l'image pfe-v2-fix3-runtime (meme torch que les agents,
# 4 threads), pour les 3 scenarios du run Docker v2. A lancer apres le run de fumee et avant les 3 runs complets :
#   powershell -ExecutionPolicy Bypass -File C:\PFE_IOT\pfe_iot_v2\docker\v2_sim_linux.ps1
# Sorties : results\byzantin_v2_linux\ (runs\<scenario>__Vote_Confiance_v2__s42.json, environnement.json,
# journal.log) ; jamais results\byzantin_v2\ (NB07 v2, lecture seule). Relancer la meme commande relit les
# scenarios termines et reprend un scenario interrompu au dernier round termine (memes parametres verifies).
# Ne touche qu'au projet pfe-v2-sim-linux (conteneur v2-sim-linux, sans reseau) ; jamais a la v1 ni a Besu.
param(
    [ValidateSet('1att_bruit_gaussien_r1', '2att_collusion_r1', '1att_sign_flip_r1')]
    [string[]]$Scenarios = @('1att_bruit_gaussien_r1', '2att_collusion_r1', '1att_sign_flip_r1')
)
$ErrorActionPreference = 'Stop'
$Docker = $PSScriptRoot
$Root = Split-Path $Docker -Parent
$Compose = 'docker-compose-sim-linux.yml'
$Sortie = Join-Path $Root 'results\byzantin_v2_linux'
Set-Location $Docker

Write-Host "[1/4] Verifications ($($Scenarios -join ', '))"
$image = docker image inspect pfe-v2-fix3-runtime:latest --format '{{.Id}}'
if ($LASTEXITCODE -ne 0) { throw 'image pfe-v2-fix3-runtime absente : lancer v2_besu_init.ps1' }
$requis = @('docker\shared_v2\manifeste.json', 'models\main_model.pth', 'models\05_fl_config.json',
            'data\processed\X_train.pkl', 'data\processed\partitions_fl.pkl') +
          @($Scenarios | ForEach-Object { "docker\shared_v2\scenarios\$_.json" })
foreach ($f in $requis) {
    if (-not (Test-Path (Join-Path $Root $f))) { throw "$f absent : lancer v2_besu_init.ps1 (donnees shared_v2)" }
}
$encours = @(docker ps --filter 'name=^v2-sim-linux$' --format '{{.Names}}')
if ($encours.Count -gt 0) { throw 'une simulation Linux tourne deja (v2-sim-linux)' }
New-Item -ItemType Directory -Force (Join-Path $Sortie 'runs') | Out-Null
Set-Content -Path (Join-Path $Sortie 'image_runtime.txt') -Value "pfe-v2-fix3-runtime:latest $image" -Encoding ascii

Write-Host '[2/4] Simulation (journal ci-dessous et dans results\byzantin_v2_linux\journal.log)'
$debut = Get-Date
$env:SCENARIOS = $Scenarios -join ','
docker compose -f $Compose up --abort-on-container-exit --exit-code-from sim-linux

Write-Host '[3/4] Code de sortie et arret du projet pfe-v2-sim-linux'
$code = docker inspect -f '{{.State.ExitCode}} oom={{.State.OOMKilled}}' v2-sim-linux
Write-Host "  v2-sim-linux : $code"
docker compose -f $Compose down
if ($LASTEXITCODE -ne 0) { Write-Warning 'docker compose down en echec (projet pfe-v2-sim-linux)' }
if ($code -ne '0 oom=false') { throw "simulation Linux en echec ($code) : voir results\byzantin_v2_linux\journal.log" }

Write-Host '[4/4] Resultats'
$env_ = Get-Content (Join-Path $Sortie 'environnement.json') -Raw | ConvertFrom-Json
foreach ($s in $Scenarios) {
    $r = $env_.scenarios.$s
    Write-Host ("  {0} : {1} rounds, VAL F1 final {2:N6}, TEST F1 {3:N6}" -f $s, $r.n_rounds, $r.val_f1_final, $r.test_f1)
}
$duree = [int]((Get-Date) - $debut).TotalMinutes
Write-Host "Termine en $duree min. Ensuite : les 3 runs complets (.\v2_run_scenario.ps1 <scenario>), puis .\v2_verify_onchain.ps1"
