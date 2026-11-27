# Run d'un scenario (graine 42) par le systeme multi-agents SPADE / XMPP, sur la chaine v2, contrat neuf.
#   powershell -ExecutionPolicy Bypass -File C:\PFE_IOT\pfe_iot_v2\docker\v2_run_scenario.ps1 1att_bruit_gaussien_r1
#   run de fumee (avant les runs complets) : ... v2_run_scenario.ps1 2att_collusion_r1 -Rounds 2
# Sorties : docker\output\run_<scenario>\ (run complet) ou run_<scenario>_fumee\ (moins de 10 rounds) : registres,
# journaux, journaux ACL, transactions, mesures, modele final, docker stats, verification on-chain. Un run interrompu
# ne se reprend pas en cours (rounds deja graves on-chain) : relancer la meme commande, l'ancien dossier est conserve
# sous <dossier>_interrompu_<date>.
# Ne touche qu'au projet pfe-v2-fix3 (conteneurs v2-fix3-*, v2-prosody) ; jamais a la v1.
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('1att_bruit_gaussien_r1', '2att_collusion_r1', '1att_sign_flip_r1')]
    [string]$Scenario,
    [ValidateRange(1, 10)]
    [int]$Rounds = 10
)
$ErrorActionPreference = 'Stop'
$Docker = $PSScriptRoot
$Py = 'C:\PFE_IOT\env_v2\Scripts\python.exe'
$Compose = 'docker-compose-fix3.yml'
Set-Location $Docker
$RunDir = if ($Rounds -lt 10) { "run_${Scenario}_fumee" } else { "run_$Scenario" }

Write-Host "[1/7] Verifications ($Scenario, $Rounds round(s), $RunDir)"
$validateurs = @(docker ps --filter 'name=^v2-besu-validator-' --format '{{.Names}}')
if ($validateurs.Count -ne 4) { throw "4 validateurs v2 attendus, $($validateurs.Count) en marche : lancer v2_besu_init.ps1" }
foreach ($f in @('.env', 'besu\runtime_keys\aggregator.key', 'shared_v2\manifeste.json', 'xmpp_pki\ca.pem',
                 'xmpp_pki\prosody_cert.pem')) {
    if (-not (Test-Path (Join-Path $Docker $f))) { throw "$f absent : lancer v2_besu_init.ps1" }
}
$encours = @(docker ps --filter 'name=^v2-fix3-' --filter 'name=^v2-prosody$' --format '{{.Names}}')
if ($encours.Count -gt 0) { throw "un run FIX 3 tourne deja : $($encours -join ', ')" }

Write-Host '[2/7] Dossier de sortie'
$Sortie = Join-Path $Docker "output\$RunDir"
if (Test-Path $Sortie) {
    $archive = "${Sortie}_interrompu_$(Get-Date -Format yyyyMMdd_HHmmss)"
    Rename-Item $Sortie $archive
    Write-Host "  ancien run conserve : $archive"
}
foreach ($p in @('aggregateur', 'esp32', 'rpizero', 'rpi3', 'jetson', 'gateway')) {
    New-Item -ItemType Directory -Force (Join-Path $Sortie $p) | Out-Null
}

Write-Host '[3/7] Contrat FLTrustRegistry neuf (majorite relative v2)'
& $Py -B besu\deploy_contract.py --sortie (Join-Path $Sortie 'contract_deployed.json')
if ($LASTEXITCODE -ne 0) { throw 'deploiement du contrat en echec' }

Write-Host '[4/7] Lancement de Prosody, des 5 agents SPADE et de l''agent agregateur'
$env:SCENARIO = $Scenario
$env:RUN_DIR = $RunDir
$env:N_ROUNDS_MAX = "$Rounds"
# run de fumee : l'agent agregateur s'arrete en erreur si la presence XMPP des 5 agents n'est pas detectee
$env:PRESENCE_OBLIGATOIRE = if ($Rounds -lt 10) { '1' } else { '0' }
$env:RUN_ID = "$Scenario-$(Get-Date -Format yyyyMMddHHmmss)"
$env:CONTRAT_RUN = "./output/$RunDir/contract_deployed.json"
Set-Content -Path (Join-Path $Sortie 'run_id.txt') -Value $env:RUN_ID -Encoding ascii
docker compose -f $Compose --env-file .env up -d
if ($LASTEXITCODE -ne 0) { throw 'docker compose up en echec' }

Write-Host '[5/7] Suivi (memoire et CPU toutes les 15 s) jusqu''a la fin de l''agent agregateur'
$Stats = Join-Path $Sortie 'docker_stats.csv'
Set-Content -Path $Stats -Value 'horodatage;conteneur;memoire;cpu' -Encoding utf8
$debut = Get-Date
while ($true) {
    $etat = docker inspect -f '{{.State.Status}}' v2-fix3-aggregator
    $t = Get-Date -Format s
    docker stats --no-stream --format '{{.Name}};{{.MemUsage}};{{.CPUPerc}}' |
        Where-Object { $_ -like 'v2-fix3-*' -or $_ -like 'v2-prosody*' -or $_ -like 'v2-besu-validator-*' } |
        ForEach-Object { Add-Content -Path $Stats -Value "$t;$_" -Encoding utf8 }
    if ($etat -ne 'running') { break }
    $min = [int]((Get-Date) - $debut).TotalMinutes
    $derniere = Get-Content (Join-Path $Sortie 'aggregateur\journal.log') -Tail 1 -ErrorAction SilentlyContinue
    Write-Host "  [$min min] $derniere"
    Start-Sleep -Seconds 15
}

Write-Host '[6/7] Codes de sortie, journaux et arret du projet FIX 3 (v1 et Besu non touches)'
$codes = @{}
foreach ($c in @('v2-fix3-aggregator', 'v2-fix3-agent-esp32', 'v2-fix3-agent-rpizero', 'v2-fix3-agent-rpi3',
                 'v2-fix3-agent-jetson', 'v2-fix3-agent-gateway')) {
    $codes[$c] = docker inspect -f '{{.State.ExitCode}} oom={{.State.OOMKilled}}' $c
}
$codes.GetEnumerator() | Sort-Object Name | ForEach-Object { Write-Host "  $($_.Name) : $($_.Value)" }
$codes | ConvertTo-Json | Set-Content -Path (Join-Path $Sortie 'codes_sortie.json') -Encoding utf8
docker compose -f $Compose --env-file .env logs --no-color --timestamps | Set-Content -Path (Join-Path $Sortie 'compose.log') -Encoding utf8
docker compose -f $Compose --env-file .env down
if ($LASTEXITCODE -ne 0) { Write-Warning 'docker compose down en echec (projet pfe-v2-fix3)' }
$refus = @(Get-ChildItem $Sortie -Recurse -Filter rejets.jsonl | Get-Content)
Write-Host "  messages ACL refuses : $($refus.Count) (detail : */rejets.jsonl)"

# presence XMPP des 5 agents a l'ouverture de chaque round (historique.json et journal de l'agregateur rejoue)
& $Py -B v2_controle_presence.py --run $Sortie
$presenceOk = $LASTEXITCODE -eq 0
$agregateurOk = $codes['v2-fix3-aggregator'] -like '0 *'
if ($presenceOk -and $agregateurOk) {
    Write-Host '  presence XMPP et agregateur : OK'
} elseif ($Rounds -lt 10) {
    throw "run de fumee en echec : presence XMPP OK=$presenceOk, agregateur OK=$agregateurOk ($($codes['v2-fix3-aggregator'])), voir aggregateur\journal.log"
} else {
    Write-Warning "presence XMPP OK=$presenceOk, agregateur OK=$agregateurOk ($($codes['v2-fix3-aggregator'])), voir aggregateur\journal.log"
}

Write-Host '[7/7] Verification on-chain'
& $Py -B v2_verify_onchain.py --scenario $Scenario --run $Sortie
$duree = [int]((Get-Date) - $debut).TotalMinutes
Write-Host "Termine en $duree min. Apres les 3 runs complets : .\v2_verify_onchain.ps1"
