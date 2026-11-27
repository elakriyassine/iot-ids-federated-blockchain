# Initialisation de la chaine Besu v2 et de l'image du runtime (a lancer une fois, depuis n'importe ou).
#   powershell -ExecutionPolicy Bypass -File C:\PFE_IOT\pfe_iot_v2\docker\v2_besu_init.ps1
#   reprise apres un arret aux etapes 5 ou 6 (cles, genesis et validateurs deja en place) :
#   powershell -ExecutionPolicy Bypass -File C:\PFE_IOT\pfe_iot_v2\docker\v2_besu_init.ps1 -Reprendre
# Ne touche qu'aux ressources de la v2 : projet pfe-v2-besu (v2-besu-validator-*, reseau pfe-v2-besu-net,
# 10.78.0.0/24, ports 18545 / 30313) et image pfe-v2-fix3-runtime. Aucune commande sur la v1. Aucun secret affiche.
param(
    # saute les etapes 1 a 4 (aucune nouvelle cle, aucun nouveau genesis, validateurs deja demarres)
    [switch]$Reprendre
)
$ErrorActionPreference = 'Stop'
$Docker = $PSScriptRoot
$Py = 'C:\PFE_IOT\env_v2\Scripts\python.exe'
Set-Location $Docker

if ($Reprendre) {
    Write-Host '[reprise] Etapes 1 a 4 sautees : verification des fichiers des etapes 2-3 et des 4 validateurs'
    if (-not (Test-Path $Py)) { throw "env_v2 introuvable : $Py" }
    $fichiers = @('besu\genesis.json', 'besu\network_config.json', 'besu\.env', 'besu\secrets\test_accounts.json',
                  '.env', 'xmpp_pki\ca.pem', 'xmpp_pki\prosody_cert.pem', 'xmpp_pki\prosody_key.pem')
    $fichiers += 1..4 | ForEach-Object { "besu\validator$_\key" }
    $fichiers += @('esp32', 'rpizero', 'rpi3', 'jetson', 'gateway', 'aggregator') | ForEach-Object { "besu\runtime_keys\$_.key" }
    $absents = @($fichiers | Where-Object { -not (Test-Path (Join-Path $Docker $_)) })
    if ($absents.Count -gt 0) { throw "fichiers absents (lancer sans -Reprendre) : $($absents -join ', ')" }
    $validateurs = @(docker ps --filter 'name=^v2-besu-validator-' --filter 'status=running' --format '{{.Names}}')
    if ($validateurs.Count -ne 4) {
        throw "4 validateurs v2 attendus en marche, $($validateurs.Count) trouves : $($validateurs -join ', ')"
    }
    Write-Host "  $($fichiers.Count) fichiers presents (non ouverts) ; validateurs en marche : $($validateurs -join ', ')"
} else {
    Write-Host '[1/6] Verifications'
    if (-not (Test-Path $Py)) { throw "env_v2 introuvable : $Py" }
    docker version --format '{{.Server.Version}}' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Docker ne repond pas' }

    Write-Host '[2/6] Cles et genesis de la v2 (nouvelles cles, jamais celles de la v1)'
    if (-not (Test-Path (Join-Path $Docker 'besu\validator1\key'))) {
        # remplace genesis.json / network_config.json (publics, herites de la v1) par ceux de la v2
        & $Py -B besu\generate_network.py --force-reset
        if ($LASTEXITCODE -ne 0) { throw 'generate_network.py a echoue' }
    } else {
        Write-Host '  reseau v2 deja genere : conserve'
    }

    Write-Host '[3/6] Cles d''execution par conteneur, docker\.env (mot de passe Redis, un mot de passe XMPP par agent)'
    & $Py -B v2_keys.py
    if ($LASTEXITCODE -ne 0) { throw 'v2_keys.py a echoue' }
    Write-Host '      Autorite de certification XMPP v2 et certificat TLS de Prosody (docker\xmpp_pki, ignore par git)'
    & $Py -B v2_xmpp_pki.py
    if ($LASTEXITCODE -ne 0) { throw 'v2_xmpp_pki.py a echoue' }

    Write-Host '[4/6] Demarrage des 4 validateurs QBFT v2'
    docker compose -f besu\docker-compose-besu.yml --env-file besu\.env up -d
    if ($LASTEXITCODE -ne 0) { throw 'demarrage Besu v2 en echec' }
}

Write-Host '[5/6] Sante de la chaine (blocs produits, 4 validateurs, f = 1) : nouvelle tentative toutes les 5 s, 180 s au plus'
# juste apres le demarrage, le RPC des validateurs peut ne pas encore repondre : on reessaie avant de conclure
$limite = (Get-Date).AddSeconds(180)
$tentative = 0
while ($true) {
    $tentative++
    $ErrorActionPreference = 'Continue'
    & $Py -B v2_verify_onchain.py --sante
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -eq 0) { break }
    if ((Get-Date) -ge $limite) { throw "chaine v2 non operationnelle apres 180 s ($tentative tentatives)" }
    Write-Host "  tentative $tentative en echec, nouvel essai dans 5 s"
    Start-Sleep -Seconds 5
}

Write-Host '[6/6] Images du runtime FIX 3 (SPADE) et de Prosody v2, donnees (docker\shared_v2)'
& $Py -B v2_prepare_data.py
if ($LASTEXITCODE -ne 0) { throw 'v2_prepare_data.py a echoue' }
docker build -t pfe-v2-fix3-runtime:latest fl_v2
if ($LASTEXITCODE -ne 0) { throw 'construction de l''image en echec' }
docker build -t pfe-v2-prosody-fix3:latest prosody_v2
if ($LASTEXITCODE -ne 0) { throw 'construction de l''image Prosody en echec' }
Write-Host 'OK - chaine v2 prete. Etape suivante (run de fumee) : .\v2_run_scenario.ps1 2att_collusion_r1 -Rounds 2'
