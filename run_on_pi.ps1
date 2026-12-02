# Runs a local .sh script on the Pi over one SSH login.
#
#   powershell -ExecutionPolicy Bypass -File run_on_pi.ps1 pi_camcheck.sh

param([Parameter(Mandatory = $true)][string]$ScriptFile)

$Pi = "xarm@10.79.89.143"
Set-Location $PSScriptRoot

$script = (Get-Content $ScriptFile -Raw) -replace "`r`n", "`n"
$b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($script))

Write-Host "Running $ScriptFile on the Pi - enter the xarm password (and sudo password if asked):" -ForegroundColor Cyan
ssh -t $Pi "echo $b64 | base64 -d > /tmp/run_on_pi.sh && bash /tmp/run_on_pi.sh"
