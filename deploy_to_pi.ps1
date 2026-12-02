# Deploys the xarm_gemini app files to the Raspberry Pi.
# Fixes folder ownership, backs up the Pi's config.py once, then copies the
# app files. SDK files on the Pi (Board.py, Camera.py, ...) are left alone.
# You'll be asked for the xarm password twice: upload, then install.
#
#   powershell -ExecutionPolicy Bypass -File deploy_to_pi.ps1

$Pi = "xarm@10.79.89.143"
$Files = @("config.py", "main.py", "arm_control.py", "executor.py", "vision.py",
           "web_ui.py", "gemini_parser.py", "CLAUDE.md")

Set-Location $PSScriptRoot

# .env holds the Gemini API key (git-ignored). Deploy it when present.
if (Test-Path ".env") { $Files += ".env" }
else { Write-Host "No .env found - the Pi will use its existing .env, or the offline parser." -ForegroundColor Yellow }

Write-Host "`n[1/2] Uploading files - enter the xarm password:" -ForegroundColor Cyan
scp @Files "${Pi}:/tmp/"
if ($LASTEXITCODE -ne 0) { Write-Host "Upload failed." -ForegroundColor Red; exit 1 }

$list = $Files -join " "
$remote = ('set -e; D=/home/xarm/xarm_gemini; ' +
           'test -f $D/config.py.bak || sudo cp $D/config.py $D/config.py.bak; ' +
           'cd /tmp; sudo cp {0} $D/; rm -f {0}; ' +
           # Folder may lack its write bit even when owned by xarm, so new
           # files could not be created there. Restore owner + permissions.
           'sudo chown -R xarm:xarm $D; sudo chmod -R u+rwX $D; ' +
           'echo; echo DEPLOY_OK; ls -l $D') -f $list

Write-Host "`n[2/2] Installing into ~/xarm_gemini - enter the xarm password again" -ForegroundColor Cyan
Write-Host "      (and your sudo password if the Pi asks for it):" -ForegroundColor Cyan
ssh -t $Pi $remote
if ($LASTEXITCODE -ne 0) { Write-Host "Install failed - see the error above." -ForegroundColor Red; exit 1 }

Write-Host "`nDone. On the Pi run:  cd ~/xarm_gemini && sudo python3 main.py" -ForegroundColor Green
