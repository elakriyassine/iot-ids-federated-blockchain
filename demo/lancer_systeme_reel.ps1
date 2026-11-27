# Run reel du runtime v2, suivi en direct par la console (v2 uniquement, lance a la main).
#   powershell -ExecutionPolicy Bypass -File C:\PFE_IOT\pfe_iot_v2\demo\lancer_systeme_reel.ps1 -Scenario 2att_collusion_r1 -Rounds 10
#   ajouter -WhatIf : affiche tout et n'execute rien (lectures seulement : docker ps / inspect, Besu, contrat de reference).
#   ajouter -RoundParRound : avant chaque round a partir du 2e, l'agregateur attend le fichier continuer_R<r> de son dossier (bouton de la console).
#   ajouter -PreDemarrage : tout le demarrage est fait (contrat, conteneurs, agents connectes, presence XMPP), puis l'agregateur
#   attend continuer_R01 avant openRound du R1 (clic de la console : automatique, ou round par round avec le fichier round_par_round).
#   Sans clic avant 3000 s, l'agregateur s'arrete sans ouvrir de round. Jamais avec -RoundParRound (le mode est choisi au clic).
#   ajouter -Demo : run de demonstration accelere (limites de CPU reparties, attente passive des threads, votes groupes,
#   meme protocole) :
#   docker\docker-compose-fix12-demo.yml, dossier run_<scenario>_<date>_demo, jamais presente comme un resultat des runs Docker v2.
# Chaque run ecrit dans un dossier neuf docker\output\live\run_<scenario>_<AAAAMMJJ_HHMMSS>\ et deploie son propre contrat.
# Etat pour la console : docker\output\live\en_cours.json (ecriture atomique). Arret : demo\arreter_systeme_reel.ps1.
# Conteneurs : `up --force-recreate` sur la liste explicite des 8 services du projet pfe-v2-fix3. Les 4 validateurs Besu
# sont dans un autre projet (pfe-v2-besu) et ne sont jamais dans cette commande. En fin de run : `docker stop` seulement.
# Aucun fichier secret n'est lu ici : docker compose lit lui-meme son fichier d'environnement.
# Duree : environ 3 a 4 min par round, plus 2 min de mise en place et de verification.
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('1att_bruit_gaussien_r1', '2att_collusion_r1', '1att_sign_flip_r1')]
    [string]$Scenario,
    [ValidateRange(1, 10)]
    [int]$Rounds = 10,
    [switch]$WhatIf,
    [switch]$Demo,
    [switch]$RoundParRound,
    [switch]$PreDemarrage,
    [int]$SuiviS = 15,
    [int]$BattementS = 60,                                        # sans nouvel etat : une ligne par minute
    [string]$RacineProjet = '',                                   # autre valeur : tests seulement
    [string]$Python = 'C:\PFE_IOT\env_v2\Scripts\python.exe'      # autre valeur : tests seulement
)
$ErrorActionPreference = 'Stop'
# $PSScriptRoot est vide dans les valeurs par defaut des parametres d'un script avance (PowerShell 5.1)
if (-not $RacineProjet) { $RacineProjet = Split-Path -Parent $PSScriptRoot }
$Docker = Join-Path $RacineProjet 'docker'
$Cli = Join-Path $RacineProjet 'dashboard\utils\besu_readonly_cli.py'
$Projet = 'pfe-v2-fix3'
$Compose = 'docker-compose-fix3.yml'
$ComposeDemo = 'docker-compose-fix12-demo.yml'
$Services = @('redis', 'prosody', 'aggregator', 'agent-esp32', 'agent-rpizero', 'agent-rpi3', 'agent-jetson', 'agent-gateway')
$ConteneursRun = @('v2-fix3-redis', 'v2-prosody', 'v2-fix3-aggregator', 'v2-fix3-agent-esp32', 'v2-fix3-agent-rpizero',
                   'v2-fix3-agent-rpi3', 'v2-fix3-agent-jetson', 'v2-fix3-agent-gateway')
$ConteneursSpade = @('v2-fix3-aggregator', 'v2-fix3-agent-esp32', 'v2-fix3-agent-rpizero', 'v2-fix3-agent-rpi3',
                     'v2-fix3-agent-jetson', 'v2-fix3-agent-gateway')
$Validateurs = @('v2-besu-validator-1', 'v2-besu-validator-2', 'v2-besu-validator-3', 'v2-besu-validator-4')
$DossiersRun = @('aggregateur', 'esp32', 'rpizero', 'rpi3', 'jetson', 'gateway')
$FichiersRequis = @('.env', 'besu\network_config.json', 'besu\runtime_keys\aggregator.key', 'shared_v2\manifeste.json',
                    'xmpp_pki\ca.pem', 'xmpp_pki\prosody_cert.pem')
$Images = @('pfe-v2-fix3-runtime:latest', 'pfe-v2-prosody-fix3:latest', 'redis:7-alpine')
$RunReference = '2att_collusion_r1'
$Rpc = 'http://127.0.0.1:18545'
$EssaisSante = 36          # 36 x 5 s : chaine, 180 s au plus
$EssaisServices = 90       # 90 x 2 s : Redis, Prosody, agents, 180 s au plus
$EssaisBloc = 12           # 12 x 5 s : le bloc doit augmenter apres le lancement, 60 s au plus
$EssaisEtat = 30           # 30 x 100 ms : remplacement de en_cours.json refuse tant que la console le lit, 3 s au plus
$env:PYTHONDONTWRITEBYTECODE = '1'

foreach ($c in $ConteneursRun + $Validateurs) {
    if ($c -notmatch '^v2-') { throw "conteneur hors v2 refuse : $c" }
}
foreach ($s in $Services) {
    if ($s -match 'besu|validator') { throw "service refuse dans le run : $s" }
}

function Invoke-SansArret([scriptblock]$Bloc) {
    # les programmes externes ecrivent leur progression sur stderr : seul leur code de sortie compte
    $ErrorActionPreference = 'Continue'
    & $Bloc
}

function Write-TexteUtf8([string]$Chemin, [string]$Texte) {
    # sans BOM, ecriture atomique : la console ne lit jamais un fichier a moitie ecrit. Si la console lit le fichier a cet instant,
    # Windows refuse le remplacement ("Cannot create a file when that file already exists") : nouvel essai toutes les 100 ms, 3 s au plus.
    $tmp = "$Chemin.tmp"
    [IO.File]::WriteAllText($tmp, $Texte, (New-Object Text.UTF8Encoding($false)))
    for ($essai = 1; $true; $essai++) {
        try { Move-Item -Force $tmp $Chemin -ErrorAction Stop; return }
        catch { if ($essai -ge $EssaisEtat) { throw } ; Start-Sleep -Milliseconds 100 }
    }
}

function Invoke-Rpc([string]$Methode, [object[]]$Parametres) {
    if (@('eth_blockNumber', 'eth_getCode') -notcontains $Methode) { throw "methode RPC refusee : $Methode" }
    $corps = @{ jsonrpc = '2.0'; id = 1; method = $Methode; params = @($Parametres) } | ConvertTo-Json -Compress -Depth 4
    $r = Invoke-RestMethod -Uri $Rpc -Method Post -ContentType 'application/json' -Body $corps -TimeoutSec 5
    if ($r.error) { throw "$Methode : $($r.error.message)" }
    return $r.result
}

function Get-Bloc {
    $h = Invoke-Rpc 'eth_blockNumber' @()
    return [Convert]::ToInt64($h.Substring(2), 16)
}

function Get-Chaine {
    # dernier bloc, code du contrat de reference (taille, SHA-256) et reponse du lecteur valide (.call() seulement)
    $e = @{ ok = $false; bloc = $null; octets = $null; sha = $null; repond = $false; round = $null; motif = $null }
    try {
        $e.bloc = Get-Bloc
        $hex = (Invoke-Rpc 'eth_getCode' @($AdresseReference, 'latest')).Substring(2)
        $octets = New-Object byte[] ($hex.Length / 2)
        for ($i = 0; $i -lt $octets.Length; $i++) { $octets[$i] = [Convert]::ToByte($hex.Substring(2 * $i, 2), 16) }
        $e.octets = $octets.Length
        $e.sha = ([BitConverter]::ToString(([Security.Cryptography.SHA256]::Create()).ComputeHash($octets)) -replace '-', '').ToLower()
        $lignes = @(Invoke-SansArret { & $Python -B $Cli --rpc $Rpc --timeout 5 --run $RunReference })
        $lu = ($lignes -join '') | ConvertFrom-Json
        $e.repond = [bool]$lu.ok
        $e.round = $lu.current_round
        if (-not $lu.ok) { $e.motif = "lecteur valide : $($lu.reason)" }
        $e.ok = $e.octets -gt 0 -and $e.repond
    } catch {
        $e.motif = $_.Exception.Message
    }
    return $e
}

function Show-Chaine($e) {
    if ($null -eq $e.bloc) {
        Write-Host "  dernier bloc : indisponible ($($e.motif))"
        Write-Host '  contrat de reference : indisponible'
        return
    }
    Write-Host "  dernier bloc : $($e.bloc)"
    Write-Host "  contrat de reference : $AdresseReference ($RunReference)"
    Write-Host "  code du contrat : $($e.octets) octets, SHA-256 $($e.sha)"
    Write-Host "  reponse du contrat : repond=$($e.repond), currentRound=$($e.round) $($e.motif)"
}

function Get-EtatConteneur([string]$Nom) {
    $l = @(docker ps -a --filter "name=^$Nom$" --format '{{.State}}')
    if ($l.Count -eq 0) { return 'absent' }
    return "$($l[0])"
}

function Get-EmpreinteValidateurs {
    # identifiant et heure de demarrage : un validateur recree ou redemarre change d'empreinte
    return (@($Validateurs | ForEach-Object { docker inspect -f '{{.Id}} {{.State.StartedAt}}' $_ }) -join ';')
}

function Stop-Run {
    foreach ($c in $ConteneursRun) {
        if ((Get-EtatConteneur $c) -eq 'running') { docker stop $c | Out-Null }
    }
}

function Write-Etat([string]$Statut, [string]$Detail = '') {
    $objet = [ordered]@{
        statut = $Statut; detail = $Detail; dossier_run = "live/$NomRun"; run_id = $RunId; scenario = $Scenario
        rounds = $Rounds; debut = $Debut; debut_epoch = $DebutEpoch; maj = (Get-Date -Format s)
        pid = $PID; projet = $Projet; conteneurs = $ConteneursRun; contrat = $AdresseContrat; demo = [bool]$Demo
        pre_demarrage = [bool]$PreDemarrage
    }
    Write-TexteUtf8 $EtatRun ($objet | ConvertTo-Json -Depth 3)
}

# ---------------------------------------------------------------------------------------- controles (lecture seule)
Write-Host "[1/8] Controles : $Scenario, $Rounds round(s)$(if ($PreDemarrage) { ', pre-demarrage' })$(if ($WhatIf) { ', mode WhatIf : rien ne sera execute' })"
if ($PreDemarrage -and $RoundParRound) { throw '-PreDemarrage et -RoundParRound : le mode est choisi au clic de la console' }
if ($PreDemarrage -and -not $Demo) { throw '-PreDemarrage : seulement avec -Demo' }
Set-Location $Docker
if (-not (Get-Command $Python -ErrorAction SilentlyContinue)) { throw "interpreteur introuvable : $Python" }
$texte = Get-Content -Raw (Join-Path $Docker $Compose)
if ($texte -notmatch "(?m)^name:\s*$Projet\s*$") { throw "$Compose : le projet n'est pas $Projet" }
if ($texte -match 'besu-validator') { throw "$Compose : un validateur Besu y est declare" }
$blocServices = $texte.Substring($texte.IndexOf('services:'), $texte.IndexOf("`nnetworks:") - $texte.IndexOf('services:'))
$declares = @([regex]::Matches($blocServices, '(?m)^  ([a-z0-9-]+):\s*$') | ForEach-Object { $_.Groups[1].Value })
if ((($declares | Sort-Object) -join ',') -ne (($Services | Sort-Object) -join ',')) {
    throw "$Compose : services differents de la liste du run : $($declares -join ', ')"
}
docker ps -q --filter 'name=^v2-besu-validator-1$' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Docker ne repond pas' }

$AdresseReference = ((Get-Content -Raw (Join-Path $Docker "output\run_$RunReference\contract_deployed.json")) | ConvertFrom-Json).contract_address
$Blocages = @()
foreach ($f in $FichiersRequis) {
    if (-not (Test-Path (Join-Path $Docker $f))) { $Blocages += "$f absent : lancer docker\v2_besu_init.ps1" }
}
if ($Demo) {
    $texteDemo = @(Get-Content (Join-Path $Docker $ComposeDemo) | Where-Object { $_ -notmatch '^\s*#' }) -join "`n"
    if ($texteDemo -match 'TORCH_THREADS|memory:|image:|command:|volumes:|container_name:') { throw "$ComposeDemo : seuls les reglages du mode de demonstration peuvent changer" }
    $servicesDemo = @([regex]::Matches($texteDemo, '(?m)^  ([a-z0-9-]+):\s*$') | ForEach-Object { $_.Groups[1].Value })
    if ((($servicesDemo | Sort-Object) -join ',') -ne (($Services | Where-Object { $_ -match '^agent-' } | Sort-Object) -join ',')) {
        throw "$ComposeDemo : seuls les reglages du mode de demonstration peuvent changer (services : $($servicesDemo -join ', '))"
    }
    $limites = @([regex]::Matches($texteDemo, 'cpus: "([\d.]+)"') | ForEach-Object { [double]::Parse($_.Groups[1].Value, [Globalization.CultureInfo]::InvariantCulture) })
    $sommeCpu = ($limites | Measure-Object -Sum).Sum
    $nCpu = [int]((docker info --format '{{.NCPU}} {{.MemTotal}}') -split ' ')[0]
    Write-Host "  mode demonstration : somme des limites des agents $sommeCpu, VM Docker $nCpu CPU"
    if ($limites.Count -ne 5 -or $sommeCpu -gt ($nCpu - 1.5)) { $Blocages += "$ComposeDemo : somme des limites $sommeCpu, au plus $($nCpu - 1.5) pour $nCpu CPU" }
}
foreach ($i in $Images) {
    docker inspect -f '{{.Id}}' $i | Out-Null
    if ($LASTEXITCODE -ne 0) { $Blocages += "image $i absente : lancer docker\v2_besu_init.ps1" }
}
$AncienConteneurs = @()
foreach ($c in $ConteneursRun) {
    $etat = Get-EtatConteneur $c
    # seuls les agents signent un run en cours : demo\lancer_demo.ps1 peut avoir redemarre Redis et Prosody seuls
    if ($etat -eq 'running' -and $ConteneursSpade -contains $c) { $Blocages += "un run tourne deja : $c" }
    elseif ($etat -ne 'absent') { $AncienConteneurs += "$c ($etat)" }
}
$ValidateursArretes = @($Validateurs | Where-Object { (Get-EtatConteneur $_) -ne 'running' })
$Avant = Get-Chaine

$Horodatage = Get-Date
$NomRun = "run_${Scenario}_$($Horodatage.ToString('yyyyMMdd_HHmmss'))$(if ($Demo) { '_demo' })"
$RunId = "$Scenario-$($Horodatage.ToString('yyyyMMddHHmmss'))"
$Debut = $Horodatage.ToString('s')
$DebutEpoch = ([DateTimeOffset]$Horodatage).ToUnixTimeSeconds()
$Live = Join-Path $Docker 'output\live'
$Sortie = Join-Path $Live $NomRun
$EtatRun = Join-Path $Live 'en_cours.json'
$ContratRun = Join-Path $Sortie 'contract_deployed.json'
$AdresseContrat = $null
$ArgsFichiers = @('-f', $Compose)
if ($Demo) { $ArgsFichiers += @('-f', $ComposeDemo) }
$ArgsUp = @('compose', '--progress', 'plain', '-p', $Projet) + $ArgsFichiers + @('--env-file', '.env', 'up', '-d', '--force-recreate', '--pull', 'never') + $Services
$ArgsLogs = @('compose', '-p', $Projet, '-f', $Compose, '--env-file', '.env', 'logs', '--no-color', '--timestamps')

# ------------------------------------------------------------------------------------------------- avant toute action
Write-Host '[2/8] Avant toute action'
if ($Demo) { Write-Host '  MODE DEMONSTRATION : CPU reparti entre les 5 agents, attente passive, votes groupes ; jamais un resultat de FIX 3' }
Write-Host "  commande exacte : docker $($ArgsUp -join ' ')"
Show-Chaine $Avant
Write-Host "  dossier du run : $Sortie"
Write-Host "  contrat neuf : $Python -B besu\deploy_contract.py --sortie $ContratRun"
Write-Host "  variables du run : RUN_ID=$RunId RUN_DIR=live/$NomRun N_ROUNDS_MAX=$Rounds"
if ($ValidateursArretes.Count -gt 0) { Write-Host "  validateurs a demarrer : docker start $($ValidateursArretes -join ' ')" }
if ($AncienConteneurs.Count -gt 0) { Write-Host "  conteneurs qui seront remplaces : $($AncienConteneurs -join ', ')" }
else { Write-Host '  conteneurs qui seront remplaces : aucun' }
Write-Host '  validateurs Besu dans la commande : aucun ; suppression de volume : aucune'
Write-Host "  en fin de run : docker stop des conteneurs encore en marche parmi $($ConteneursRun -join ' ')"
foreach ($b in $Blocages) { Write-Host "  BLOCAGE : $b" -ForegroundColor Red }

if ($RoundParRound) { Write-Host '  mode round par round : le systeme attend apres chaque round, bloc ecrit' }
if ($PreDemarrage) { Write-Host '  pre-demarrage : le systeme demarre puis attend continuer_R01 (clic de la console) avant openRound du R1' }
if ($WhatIf) {
    Write-Host "WhatIf : rien n'a ete execute, aucun dossier n'a ete cree."
    exit 0
}
if ($Blocages.Count -gt 0) { throw "lancement refuse : $($Blocages -join ' ; ')" }
if (Test-Path $Sortie) { throw "dossier deja present, jamais ecrase : $Sortie" }

# --------------------------------------------------------------------------------------------------- chaine Besu v2
Write-Host '[3/8] Chaine Besu v2'
foreach ($v in $ValidateursArretes) {
    docker start $v | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "docker start $v a echoue" }
    Write-Host "  $v demarre"
}
$essai = 0
while ($true) {
    $essai++
    Invoke-SansArret { & $Python -B v2_verify_onchain.py --sante }
    if ($LASTEXITCODE -eq 0) { break }
    if ($essai -ge $EssaisSante) { throw 'chaine v2 non operationnelle apres 180 s' }
    Start-Sleep -Seconds 5
}
$Avant = Get-Chaine
Show-Chaine $Avant
if (-not $Avant.ok) { throw "contrat de reference sans reponse : $($Avant.motif)" }
$EmpreinteValidateurs = Get-EmpreinteValidateurs

# ------------------------------------------------------------------------------------------------- dossier et contrat
Write-Host '[4/8] Dossier neuf et contrat neuf'
foreach ($p in $DossiersRun) { New-Item -ItemType Directory -Force (Join-Path $Sortie $p) | Out-Null }
Set-Content -Path (Join-Path $Sortie 'run_id.txt') -Value $RunId -Encoding ascii
if ($RoundParRound) { Set-Content -Path (Join-Path $Sortie 'aggregateur\round_par_round') -Value $RunId -Encoding ascii }
if ($PreDemarrage) { Set-Content -Path (Join-Path $Sortie 'aggregateur\pre_demarrage') -Value $RunId -Encoding ascii }
if ($Demo) {
    $marque = [ordered]@{ mode = 'demonstration_acceleree'; reference = "run_$Scenario"; compose = $ComposeDemo }
    Write-TexteUtf8 (Join-Path $Sortie 'run_demo.json') ($marque | ConvertTo-Json)
}
Write-Etat 'demarrage'
try {
    Invoke-SansArret { & $Python -B besu\deploy_contract.py --sortie $ContratRun }
    if ($LASTEXITCODE -ne 0) { throw 'deploiement du contrat en echec' }
    $AdresseContrat = ((Get-Content -Raw $ContratRun) | ConvertFrom-Json).contract_address
    if ($AdresseContrat -eq $AdresseReference) { throw 'le contrat du run porte l adresse du contrat de reference' }
    Write-Host "  contrat du run : $AdresseContrat"
    Write-Etat 'demarrage'

    # ---------------------------------------------------------------------------------------------- lancement du run
    Write-Host '[5/8] Lancement : Redis, Prosody, agregateur et 5 agents SPADE'
    $env:SCENARIO = $Scenario
    $env:RUN_DIR = "live/$NomRun"
    $env:N_ROUNDS_MAX = "$Rounds"
    # sous 10 rounds, l'agregateur s'arrete en erreur si la presence XMPP des 5 agents n'est pas detectee
    $env:PRESENCE_OBLIGATOIRE = if ($Rounds -lt 10) { '1' } else { '0' }
    $env:RUN_ID = $RunId
    $env:CONTRAT_RUN = "./output/live/$NomRun/contract_deployed.json"
    Write-Host "  docker $($ArgsUp -join ' ')"
    # une ligne par conteneur (Started) ; toute ligne inconnue, donc tout message d'erreur, reste affichee
    Invoke-SansArret { docker @ArgsUp 2>&1 | ForEach-Object { "$_" } | Where-Object { $_ -notmatch 'Recreate|Creating|Created|Starting|Stopping|Stopped|Waiting|Healthy|Running|Removing|Removed' } }
    if ($LASTEXITCODE -ne 0) { throw 'docker compose up en echec' }

    Write-Host '[6/8] Sante des services et de la chaine apres le lancement'
    $sains = $false
    for ($k = 0; $k -lt $EssaisServices -and -not $sains; $k++) {
        $sains = $true
        foreach ($c in @('v2-fix3-redis', 'v2-prosody')) {
            if ((docker inspect -f '{{.State.Health.Status}}' $c) -ne 'healthy') { $sains = $false }
        }
        if (-not $sains) { Start-Sleep -Seconds 2 }
    }
    if (-not $sains) { throw 'Redis ou Prosody non sain apres 180 s' }
    foreach ($c in $ConteneursRun) {
        $labels = (docker inspect -f '{{json .Config.Labels}}' $c) | ConvertFrom-Json
        if ($labels.'com.docker.compose.project' -ne $Projet) { throw "$c n'appartient pas au projet $Projet" }
    }
    Write-Host "  Redis et Prosody sains ; 8 conteneurs dans le projet $Projet"
    if ($Demo) {
        foreach ($c in $ConteneursSpade) { Write-Host "  $c : $(docker inspect -f '{{.HostConfig.NanoCpus}}' $c) nano-CPU" }
    }

    $blocDepart = $Avant.bloc
    $monte = $false
    for ($k = 0; $k -lt $EssaisBloc -and -not $monte; $k++) {
        try { $monte = (Get-Bloc) -gt $blocDepart } catch { $monte = $false }
        if (-not $monte) { Start-Sleep -Seconds 5 }
    }
    $Apres = Get-Chaine
    Show-Chaine $Apres
    $ecarts = @()
    if (-not $monte) { $ecarts += "le bloc n'augmente plus depuis $blocDepart" }
    if (-not $Apres.ok -or $Apres.sha -ne $Avant.sha -or $Apres.round -ne $Avant.round) { $ecarts += 'contrat de reference different ou sans reponse' }
    if ((Get-EmpreinteValidateurs) -ne $EmpreinteValidateurs) { $ecarts += 'un validateur a ete recree ou redemarre' }
    if ($ecarts.Count -gt 0) { throw "controle apres lancement : $($ecarts -join ' ; ')" }
    Write-Host '  le bloc augmente, le contrat de reference repond a l identique, validateurs inchanges'
    Write-Etat 'en_cours'

    # ------------------------------------------------------------------------------------------------------- suivi
    Write-Host "[7/8] Suivi toutes les $SuiviS s, jusqu'a la fin de l'agregateur (arret : demo\arreter_systeme_reel.ps1)"
    $Stats = Join-Path $Sortie 'docker_stats.csv'
    Set-Content -Path $Stats -Value 'horodatage;conteneur;memoire;cpu' -Encoding ascii
    $t0 = Get-Date
    $Journal = Join-Path $Sortie 'aggregateur\journal.log'
    $LignesVues = 0
    $DernierEtat = 'demarrage des agents'
    $DerniereLigne = Get-Date
    while ($true) {
        $etat = docker inspect -f '{{.State.Status}}' v2-fix3-aggregator
        $t = Get-Date -Format s
        docker stats --no-stream --format '{{.Name}};{{.MemUsage}};{{.CPUPerc}}' @ConteneursRun @Validateurs |
            ForEach-Object { Add-Content -Path $Stats -Value "$t;$_" -Encoding ascii }
        if ($etat -ne 'running') { break }
        # une ligne seulement quand l'etat change : les lignes nouvelles du journal, toutes, meme entre deux lectures
        $lignes = @(Get-Content $Journal -ErrorAction SilentlyContinue)
        $min = [int][math]::Floor(((Get-Date) - $t0).TotalMinutes)
        foreach ($ligne in @($lignes | Select-Object -Skip $LignesVues)) {
            if ($ligne -match '\S' -and $ligne -notmatch 'registre\.json ecrit|\| torch ') {
                Write-Host "  [$min min] $ligne"
                $DernierEtat = $ligne
                $DerniereLigne = Get-Date
            }
        }
        $LignesVues = $lignes.Count
        if (((Get-Date) - $DerniereLigne).TotalSeconds -ge $BattementS) {
            $bloc = try { "bloc $(Get-Bloc)" } catch { 'chaine sans reponse' }
            Write-Host "  [$min min] en cours, $bloc ; dernier etat : $DernierEtat"
            $DerniereLigne = Get-Date
        }
        Start-Sleep -Seconds $SuiviS
    }

    # -------------------------------------------------------------------------------------------------- fin du run
    Write-Host '[8/8] Fin du run : codes de sortie, journaux, arret (docker stop), verification on-chain'
    $codes = [ordered]@{}
    foreach ($c in $ConteneursSpade) { $codes[$c] = "$(docker inspect -f '{{.State.ExitCode}} oom={{.State.OOMKilled}}' $c)" }
    $codes.GetEnumerator() | ForEach-Object { Write-Host "  $($_.Key) : $($_.Value)" }
    Write-TexteUtf8 (Join-Path $Sortie 'codes_sortie.json') ($codes | ConvertTo-Json)
    Invoke-SansArret { docker @ArgsLogs } | Set-Content -Path (Join-Path $Sortie 'compose.log') -Encoding utf8
    Stop-Run
    $refus = @(Get-ChildItem $Sortie -Recurse -Filter rejets.jsonl | Get-Content)
    Write-Host "  messages ACL refuses : $($refus.Count) (detail : */rejets.jsonl)"

    $agregateurOk = "$($codes['v2-fix3-aggregator'])" -like '0 *'
    $verifie = $false
    $presenceOk = $false
    if ($agregateurOk -and (Test-Path (Join-Path $Sortie 'aggregateur\registre.json'))) {
        Invoke-SansArret { & $Python -B v2_controle_presence.py --run $Sortie }
        $presenceOk = $LASTEXITCODE -eq 0
        Invoke-SansArret { & $Python -B v2_verify_onchain.py --scenario $Scenario --run $Sortie }
        $fichierVerif = Join-Path $Sortie 'verification_onchain.json'
        if (Test-Path $fichierVerif) { $verifie = [bool]((Get-Content -Raw $fichierVerif) | ConvertFrom-Json).ok }
    }

    $Fin = Get-Chaine
    Show-Chaine $Fin
    if (-not $Fin.ok -or $Fin.sha -ne $Avant.sha -or $Fin.round -ne $Avant.round) {
        Write-Warning 'contrat de reference different ou sans reponse en fin de run'
        $verifie = $false
    }
    if (-not $agregateurOk) {
        Write-Etat 'interrompu' "agregateur : $($codes['v2-fix3-aggregator'])"
        Write-Warning "run interrompu : agregateur $($codes['v2-fix3-aggregator']), voir aggregateur\journal.log"
        exit 1
    }
    if (-not ($verifie -and $presenceOk)) {
        Write-Etat 'termine_avec_ecarts' "verification on-chain OK=$verifie, presence XMPP OK=$presenceOk"
        Write-Warning "run termine avec ecarts : verification on-chain OK=$verifie, presence XMPP OK=$presenceOk"
        exit 1
    }
    Write-Etat 'termine'
    Write-Host "OK - run termine et verifie on-chain : $Sortie"
} catch {
    Write-Host "ARRET DU RUN : $($_.Exception.Message)" -ForegroundColor Red
    Stop-Run
    Write-Etat 'echec' $_.Exception.Message
    throw
}
