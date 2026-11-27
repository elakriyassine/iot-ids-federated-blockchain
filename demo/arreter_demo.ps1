# Arret de la console de soutenance (v2 uniquement).
#   powershell -ExecutionPolicy Bypass -File C:\PFE_IOT\pfe_iot_v2\demo\arreter_demo.ps1
# Arrete demo_lab (Streamlit sur 18503) et le serveur LLM de demo_lab (18504), lances par demo\lancer_demo.ps1 ou a la
# main, puis les conteneurs v2 demarres par lancer_demo.ps1 (`docker stop` seulement : jamais rm ni down, aucun
# conteneur de la v1). Redis et Prosody sont optionnels : arretes s'ils tournent, sinon une ligne grise. Les registres
# des runs et la chaine v2 sont conserves (les validateurs redemarrent avec lancer_demo.ps1).
# Dans les deux modes, un run pre-demarre qui attend encore son clic (drapeau pre_demarrage, sans continuer_R01) est arrete
# par demo\arreter_systeme_reel.ps1 (docker stop des conteneurs du run : agents, agregateur, Redis, Prosody ; jamais les validateurs).
param(
    [switch]$GarderDocker     # n'arrete pas les conteneurs (seulement demo_lab, le serveur LLM et le run pre-demarre)
)
$ErrorActionPreference = 'Stop'
$Optionnels = @('v2-prosody', 'v2-fix3-redis')     # deploiement Docker seulement : jamais requis par la console
$Conteneurs = $Optionnels + @('v2-besu-validator-4', 'v2-besu-validator-3', 'v2-besu-validator-2', 'v2-besu-validator-1')
$Racine = Split-Path -Parent $PSScriptRoot
$EtatRun = Join-Path $Racine 'docker\output\live\en_cours.json'

Write-Host '1. Processus de la demo'
$procs = @(Get-CimInstance Win32_Process | Where-Object {
    $cl = $_.CommandLine
    $cl -and (($cl -like '*demo_lab\llm_server\server.py*') -or
              ($cl -like '*streamlit*' -and $cl -like '*run app.py*' -and $cl -like '*18503*'))
})
if ($procs.Count -eq 0) { Write-Host '   aucun processus de la demo en cours' }
foreach ($p in $procs) {
    Write-Host "   arret du processus $($p.ProcessId) : $($p.CommandLine)"
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
}

Write-Host '2. Run pre-demarre (FIX 16)'
$pre = $null
if (Test-Path $EtatRun) {
    $etat = (Get-Content -Raw $EtatRun) | ConvertFrom-Json
    $agg = Join-Path $Racine "docker\output\$($etat.dossier_run)\aggregateur"
    if (@('demarrage', 'en_cours') -contains $etat.statut -and (Test-Path (Join-Path $agg 'pre_demarrage')) -and -not (Test-Path (Join-Path $agg 'continuer_R01'))) { $pre = $etat }
}
if ($pre) {
    Write-Host "   arret du run pre-demarre $($pre.run_id) (jamais lance) : demo\arreter_systeme_reel.ps1"
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'arreter_systeme_reel.ps1')
} else { Write-Host '   aucun run pre-demarre en attente' -ForegroundColor DarkGray }

if (-not $GarderDocker) {
    Write-Host '3. Conteneurs v2 (docker stop uniquement)'
    foreach ($c in $Conteneurs) {
        if ($c -notmatch '^v2-') { throw "conteneur hors v2 refuse : $c" }
        $enMarche = @(docker ps --filter "name=^$c$" --format '{{.Names}}')
        if ($enMarche.Count -eq 0) {
            $txt = if ($Optionnels -contains $c) { "   $c arrete ou absent : non requis pour la console" } else { "   $c deja arrete" }
            Write-Host $txt -ForegroundColor DarkGray
            continue
        }
        docker stop $c | Out-Null
        if ($LASTEXITCODE -ne 0) { Write-Warning "docker stop $c a echoue" } else { Write-Host "   $c arrete" }
    }
}
Write-Host 'OK - demo arretee'
