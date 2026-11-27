# Arret du run reel en cours (v2 uniquement, lance a la main).
#   powershell -ExecutionPolicy Bypass -File C:\PFE_IOT\pfe_iot_v2\demo\arreter_systeme_reel.ps1
#   ajouter -WhatIf : affiche tout et n'execute rien.
# `docker stop` des 8 conteneurs du run seulement. Rien n'est supprime. Les 4 validateurs Besu restent en marche.
# Un run arrete ne se reprend pas (rounds deja graves on-chain, etat des agents en memoire) et ne laisse aucun
# registre.json : ses journaux, historique.json et son contrat restent lisibles dans son dossier.
param(
    [switch]$WhatIf,
    [string]$RacineProjet = ''                                    # autre valeur : tests seulement
)
$ErrorActionPreference = 'Stop'
if (-not $RacineProjet) { $RacineProjet = Split-Path -Parent $PSScriptRoot }
$Conteneurs = @('v2-fix3-aggregator', 'v2-fix3-agent-esp32', 'v2-fix3-agent-rpizero', 'v2-fix3-agent-rpi3',
                'v2-fix3-agent-jetson', 'v2-fix3-agent-gateway', 'v2-prosody', 'v2-fix3-redis')
$EtatRun = Join-Path $RacineProjet 'docker\output\live\en_cours.json'

$EnMarche = @()
foreach ($c in $Conteneurs) {
    if ($c -notmatch '^v2-' -or $c -match 'besu') { throw "conteneur refuse : $c" }
    $l = @(docker ps --filter "name=^$c$" --format '{{.Names}}')
    if ($LASTEXITCODE -ne 0) { throw 'Docker ne repond pas' }
    if ($l.Count -gt 0) { $EnMarche += $c }
    else { Write-Host "  $c arrete ou absent" -ForegroundColor DarkGray }
}
foreach ($c in $EnMarche) { Write-Host "  commande : docker stop $c" }
if ($WhatIf) {
    Write-Host "WhatIf : rien n'a ete execute."
    exit 0
}
foreach ($c in $EnMarche) {
    docker stop $c | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Warning "docker stop $c a echoue" } else { Write-Host "  $c arrete" }
}
if (Test-Path $EtatRun) {
    $etat = (Get-Content -Raw $EtatRun) | ConvertFrom-Json
    if (@('demarrage', 'en_cours') -contains $etat.statut) {
        $etat.statut = 'interrompu'
        $etat.detail = 'arrete par demo\arreter_systeme_reel.ps1'
        $etat.maj = Get-Date -Format s
        $tmp = "$EtatRun.tmp"
        [IO.File]::WriteAllText($tmp, ($etat | ConvertTo-Json -Depth 3), (New-Object Text.UTF8Encoding($false)))
        for ($essai = 1; $true; $essai++) {         # la console peut lire le fichier a cet instant : nouvel essai, 3 s au plus
            try { Move-Item -Force $tmp $EtatRun -ErrorAction Stop; break }
            catch { if ($essai -ge 30) { throw } ; Start-Sleep -Milliseconds 100 }
        }
        Write-Host "  en_cours.json : run $($etat.run_id) marque interrompu"
    }
}
Write-Host 'OK - conteneurs du run arretes, rien de supprime, validateurs Besu non touches'
