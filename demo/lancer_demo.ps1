# Console SOC de soutenance en un clic (v2 uniquement).
#   powershell -ExecutionPolicy Bypass -File C:\PFE_IOT\pfe_iot_v2\demo\lancer_demo.ps1
# Etapes :
#   1. demarre les conteneurs v2 EXISTANTS - `docker start` seulement : jamais up, rm, down, ni aucun conteneur de la
#      v1 (besu-validator-* sans prefixe v2-) : les 4 validateurs Besu (v2-besu-validator-1..4, requis) ; Redis
#      (v2-fix3-redis) et Prosody (v2-prosody) s'ils existent (optionnels : ils ne servent qu'au deploiement Docker,
#      que la console montre depuis les fichiers du run ; absents, une ligne grise le dit, sans bloquer) ;
#   2. sante de la chaine v2 (docker\v2_verify_onchain.py --sante, avec reprises) ;
#   3. serveur LLM v2 (demo_lab\llm_server\server.py --modele v2_rev3, Python de env_llm, 127.0.0.1:18504), /health ;
#   4. SHA-256 du modele de la demo (config/modele_demo.json) ;
#   5. controle rapide de la console : demo_lab\check_demo_lab.py --besu live --rapide ;
#   6. si tout est vert (chaine v2, LLM v2, SHA du modele, controle rapide) : console sur 127.0.0.1:18503,
#      navigateur, "Systeme pret". Sinon : la commande exacte a relancer est affichee et la console n'est pas ouverte.
#   7. pre-demarrage en arriere-plan du scenario par defaut de la console (collusion, 10 rounds, mode demo) :
#      lancer_systeme_reel.ps1 -Demo -PreDemarrage (par la liste fermee de demo_lab\core\live_launch.py), sortie dans
#      demo_lab\logs\lanceur.log. Tout le demarrage est fait, puis le round 1 attend le clic de la console. Rien si un run est actif.
# Arret : demo\arreter_demo.ps1 (arrete aussi le run pre-demarre). Aucun fichier secret n'est lu par ce script.
param(
    [switch]$SansNavigateur,                       # n'ouvre pas le navigateur (la console est lancee)
    [switch]$SansPreDemarrage,                     # pas de run pre-demarre
    [ValidateSet('1att_bruit_gaussien_r1', '2att_collusion_r1', '1att_sign_flip_r1')]
    [string]$PreScenario = '2att_collusion_r1',
    [ValidateRange(1, 10)]
    [int]$PreRounds = 10
)
$ErrorActionPreference = 'Stop'
$Racine = Split-Path -Parent $PSScriptRoot                       # C:\PFE_IOT\pfe_iot_v2
$PyV2 = 'C:\PFE_IOT\env_v2\Scripts\python.exe'
$PyLLM = 'C:\PFE_IOT\env_llm\Scripts\python.exe'
$Requis = @('v2-besu-validator-1', 'v2-besu-validator-2', 'v2-besu-validator-3', 'v2-besu-validator-4')
$Optionnels = @('v2-fix3-redis', 'v2-prosody')     # deploiement Docker seulement : jamais requis par la console
$UrlLLM = 'http://127.0.0.1:18504/health'
$UrlDemo = 'http://127.0.0.1:18503'
$Ici = $PSCommandPath
$Echecs = @()

foreach ($py in @($PyV2, $PyLLM)) {
    if (-not (Test-Path $py)) { throw "interpreteur introuvable : $py" }
}
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:HF_HUB_OFFLINE = '1'

function Get-Sante([string]$Url) {
    try { return Invoke-RestMethod -Uri $Url -TimeoutSec 2 } catch { return $null }
}

# ------------------------------------------------------------------------------------------------ 0. run pre-demarre (FIX 16)
# Un run pre-demarre qui attend encore son clic (lancement precedent de ce script) : arret propre par demo\arreter_demo.ps1 -GarderDocker
# (console, serveur LLM, run pre-demarre ; jamais les validateurs). Le controle rapide (etape 5) exige une page au repos ; l'etape 7 en
# pre-demarre un neuf.
$EtatRun = Join-Path $Racine 'docker\output\live\en_cours.json'
if (Test-Path $EtatRun) {
    $etat = (Get-Content -Raw $EtatRun) | ConvertFrom-Json
    $agg = Join-Path $Racine "docker\output\$($etat.dossier_run)\aggregateur"
    if (@('demarrage', 'en_cours') -contains $etat.statut -and (Test-Path (Join-Path $agg 'pre_demarrage')) -and -not (Test-Path (Join-Path $agg 'continuer_R01'))) {
        Write-Host "0. Run pre-demarre $($etat.run_id) en attente : arret par demo\arreter_demo.ps1 -GarderDocker"
        & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'arreter_demo.ps1') -GarderDocker
    }
}

# ------------------------------------------------------------------------------------------------ 1. conteneurs v2
Write-Host '1. Conteneurs v2 (docker start uniquement)'
foreach ($c in $Requis + $Optionnels) {
    if ($c -notmatch '^v2-') { throw "conteneur hors v2 refuse : $c" }
    $optionnel = $Optionnels -contains $c
    $existe = @(docker ps -a --filter "name=^$c$" --format '{{.Names}}')
    if ($existe.Count -eq 0) {
        if ($optionnel) { Write-Host "   $c absent : non requis pour la console" -ForegroundColor DarkGray }
        else { $Echecs += "conteneur $c absent : le recreer avec les scripts de docker\GUIDE_RUN_V2.md" }
        continue
    }
    $etat = docker inspect -f '{{.State.Running}}' $c
    if ($etat -eq 'true') { Write-Host "   $c en marche" ; continue }
    docker start $c | Out-Null
    if ($LASTEXITCODE -eq 0) { Write-Host "   $c demarre" }
    elseif ($optionnel) { Write-Host "   $c non demarre : non requis pour la console" -ForegroundColor DarkGray }
    else { $Echecs += "docker start $c" }
}

# ------------------------------------------------------------------------------------------------ 2. chaine v2
Write-Host '2. Sante de la chaine v2'
Push-Location (Join-Path $Racine 'docker')
try {
    $ok = $false
    for ($i = 1; $i -le 12 -and -not $ok; $i++) {
        & $PyV2 -B v2_verify_onchain.py --sante
        if ($LASTEXITCODE -eq 0) { $ok = $true } else { Write-Host "   pas encore prete (essai $i/12), nouvel essai dans 10 s" ; Start-Sleep -Seconds 10 }
    }
    if (-not $ok) { $Echecs += "chaine v2 : cd $Racine\docker ; & $PyV2 -B v2_verify_onchain.py --sante" }
} finally { Pop-Location }

# ------------------------------------------------------------------------------------------------ 3. serveur LLM v2
Write-Host '3. Serveur LLM v2 (127.0.0.1:18504)'
$h = Get-Sante $UrlLLM
if ($h -and $h.modele -ne 'v2_rev3') {
    $Echecs += "un autre serveur LLM repond sur 18504 (modele $($h.modele)) : demo\arreter_demo.ps1 puis $Ici"
} elseif (-not $h) {
    $serveur = Join-Path $Racine 'demo_lab\llm_server\server.py'
    Start-Process -FilePath $PyLLM -ArgumentList @('-B', $serveur, '--modele', 'v2_rev3') -WindowStyle Minimized | Out-Null
    $limite = (Get-Date).AddSeconds(180)
    do { Start-Sleep -Seconds 2 ; $h = Get-Sante $UrlLLM } while (-not $h -and (Get-Date) -lt $limite)
}
if ($h -and $h.modele -eq 'v2_rev3' -and $h.provenance_ok) { Write-Host "   pret : $($h.description)" }
elseif (-not ($Echecs -match 'serveur LLM')) { $Echecs += "serveur LLM v2 : & $PyLLM -B $Racine\demo_lab\llm_server\server.py --modele v2_rev3" }

# ------------------------------------------------------------------------------------------------ 4. modele
Write-Host '4. SHA-256 du modele de la demo'
Push-Location $Racine
try {
    & $PyV2 -B -c "import sys; from src_fl import demo_v2; m = demo_v2.modele_demo(); print('   ' + m['fichier'] + ' : SHA-256 ' + ('conforme' if m['sha256_ok'] else 'DIFFERENT')); sys.exit(0 if m['sha256_ok'] else 1)"
    if ($LASTEXITCODE -ne 0) { $Echecs += "modele : config/modele_demo.json et le fichier du modele different" }
} finally { Pop-Location }

# ------------------------------------------------------------------------------------------------ 5. controle rapide
if ($Echecs.Count -eq 0) {
    Write-Host '5. Controle rapide de la console (check_demo_lab.py --besu live --rapide, 1 a 3 min)'
    Push-Location $Racine
    try {
        & $PyV2 -B demo_lab\check_demo_lab.py --besu live --rapide | Select-Object -Last 3
        if ($LASTEXITCODE -ne 0) { $Echecs += "controle : cd $Racine ; & $PyV2 -B demo_lab\check_demo_lab.py --besu live --rapide" }
    } finally { Pop-Location }
}

if ($Echecs.Count -gt 0) {
    Write-Host ''
    Write-Host 'Systeme non pret. A relancer :' -ForegroundColor Yellow
    $Echecs | ForEach-Object { Write-Host "   - $_" }
    Write-Host "Puis : $Ici"
    exit 1
}

# ------------------------------------------------------------------------------------------------ 6. console
Write-Host '6. Console (127.0.0.1:18503)'
$sd = $null
try { $sd = Invoke-WebRequest -Uri "$UrlDemo/_stcore/health" -UseBasicParsing -TimeoutSec 2 } catch { }
if (-not $sd) {
    $args_ = @('-B', '-m', 'streamlit', 'run', 'app.py', '--server.port', '18503', '--server.address', '127.0.0.1')
    Start-Process -FilePath $PyV2 -ArgumentList $args_ -WorkingDirectory (Join-Path $Racine 'demo_lab') -WindowStyle Minimized | Out-Null
    $limite = (Get-Date).AddSeconds(90)
    do {
        Start-Sleep -Seconds 2
        try { $sd = Invoke-WebRequest -Uri "$UrlDemo/_stcore/health" -UseBasicParsing -TimeoutSec 2 } catch { $sd = $null }
    } while (-not $sd -and (Get-Date) -lt $limite)
    if (-not $sd) { Write-Host "Systeme non pret. A relancer : cd $Racine\demo_lab ; & $PyV2 -B -m streamlit run app.py --server.port 18503 --server.address 127.0.0.1" ; exit 1 }
}
if (-not $SansNavigateur) { Start-Process $UrlDemo }
$pret = "Syst$([char]0xE8)me pr$([char]0xEA)t $([char]0x2713)"     # accents built at run time: this file stays ASCII
Write-Host "$pret  $UrlDemo  (arret : demo\arreter_demo.ps1)" -ForegroundColor Green

# ------------------------------------------------------------------------------------------------ 7. pre-demarrage
if (-not $SansPreDemarrage) {
    Write-Host "7. Pre-demarrage du systeme reel : $PreScenario, $PreRounds round(s) (environ 1 min 40 s ; le round 1 attend le clic)"
    Push-Location $Racine
    try {
        & $PyV2 -B -m demo_lab.core.live_launch $PreScenario $PreRounds
    } finally { Pop-Location }
}
