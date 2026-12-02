#!/bin/bash
# Runs ON THE PI (sent by start_on_pi.ps1). Frees the servo-bus GPIO pins
# (BCM 4, 17, 27), then starts the app as root.
cd /home/xarm/xarm_gemini || { echo "~/xarm_gemini not found"; exit 1; }

echo "== 1. Stopping any leftover copy of this app =="
# [p] stops pgrep/pkill from matching their own command line.
if pgrep -f "[p]ython3 main.py" >/dev/null; then
    sudo pkill -f "[p]ython3 main.py"; sleep 1; echo "stopped"
else
    echo "none running"
fi

echo "== 2. Stopping Hiwonder's auto-start programs (until next reboot) =="
svcs=$(systemctl list-units --type=service --state=running --no-legend --plain 2>/dev/null \
       | awk '{print $1}' | grep -iE "armpi|hiwonder")
for s in $svcs; do
    echo "stopping service $s"; sudo systemctl stop "$s"
done
if pgrep -f "[/]home/xarm/ArmPi/" >/dev/null; then
    echo "stopping:"; pgrep -af "[/]home/xarm/ArmPi/"
    sudo pkill -f "[/]home/xarm/ArmPi/"; sleep 1
fi
[ -z "$svcs" ] && echo "no Hiwonder service running"

echo "== 3. Who holds GPIO 4 / 17 / 27 now =="
gpioinfo 2>/dev/null | grep -wE "GPIO4|GPIO17|GPIO27" || echo "(gpioinfo not available)"

echo "== 4. Starting the app (Ctrl+C to stop) =="
exec sudo python3 main.py
