# Frees the GPIO pins on the Pi and starts the app, in one SSH login.
# The app keeps running in this window; Ctrl+C stops it.
#
#   powershell -ExecutionPolicy Bypass -File start_on_pi.ps1

$Pi = "xarm@10.79.89.143"
Set-Location $PSScriptRoot

# Send pi_start.sh inline (base64) so only one password prompt is needed.
$script = (Get-Content .\pi_start.sh -Raw) -replace "`r`n", "`n"
$b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($script))

Write-Host "Connecting to the Pi - enter the xarm password (and sudo password if asked):" -ForegroundColor Cyan
ssh -t $Pi "echo $b64 | base64 -d > /tmp/pi_start.sh && bash /tmp/pi_start.sh"
