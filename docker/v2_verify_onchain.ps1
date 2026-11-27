# Verification on-chain (lectures seulement) d'un ou de tous les scenarios termines.
#   powershell -ExecutionPolicy Bypass -File C:\PFE_IOT\pfe_iot_v2\docker\v2_verify_onchain.ps1 [scenario]
# Sans argument : les 3 scenarios dont le dossier docker\output\run_<scenario> existe, puis la comparaison
# simulation <-> Docker (results\metrics\fix3_*.csv et fix3_resume.json).
param([string]$Scenario = '')
$ErrorActionPreference = 'Stop'
$Docker = $PSScriptRoot
$Py = 'C:\PFE_IOT\env_v2\Scripts\python.exe'
Set-Location $Docker
& $Py -B v2_verify_onchain.py --sante
if ($LASTEXITCODE -ne 0) { throw 'chaine v2 injoignable (validateurs arretes ?)' }
$liste = if ($Scenario) { @($Scenario) } else { @('1att_bruit_gaussien_r1', '2att_collusion_r1', '1att_sign_flip_r1') }
foreach ($s in $liste) {
    if (Test-Path (Join-Path $Docker "output\run_$s\aggregateur\resultat.json")) {
        & $Py -B v2_verify_onchain.py --scenario $s
    } else {
        Write-Host "absent ou incomplet : run_$s"
    }
}
if (-not $Scenario) { & $Py -B v2_compare_sim.py }
