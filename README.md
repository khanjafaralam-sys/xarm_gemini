# ArmPi Gemini Commander

Type natural-language commands ("Move the red block to the left bin",
"Sort all blocks") and the ArmPi finds, picks and places colour blocks.

## Files

| File | Role |
|---|---|
| `main.py` | Entry point: threads, command routing, terminal prompt, main vision loop |
| `config.py` | Link lengths, servo mapping, named locations, camera calibration; loads the API key from `.env` |
| `gemini_parser.py` | Text → JSON intent via Gemini (offline keyword fallback) |
| `vision.py` | LAB colour detection, stability check, pixel → cm mapping |
| `arm_control.py` | IK (`IK('arm')` with L1–L4), degrees → pulses, `Board.setBusServoPulse` |
| `executor.py` | Task thread: home → detect → pick → place → loop |
| `web_ui.py` | Command page on :8000 (video comes from `MjpgServer.py` on :8080) |

## Install on the Pi

1. Copy this folder to the Pi, e.g. `/home/xarm/ArmPi/armpi_gemini/`.
2. Copy your SDK files next to `main.py`: `Board.py`, `BusServoCmd.py`,
   `Camera.py`, `MjpgServer.py`, `InverseKinematics.py`, `Transform.py`,
   `LABConfig.py`. The Hiwonder tree at `/home/xarm/ArmPi` must still exist,
   because `Camera.py` needs `CameraCalibration/`. Set `ARMPI_ROOT` if yours is elsewhere.
3. `pip3 install -r requirements.txt`
   - Add your Gemini API key: `cp .env.example .env`, then set
     `GEMINI_API_KEY=...` in `.env`. The file is git-ignored. Without a key
     the app falls back to the offline keyword parser.
4. Stop Hiwonder's auto-start ArmPi service first. It holds the camera, the
   servo serial port and port 8080. Find it with `systemctl list-units | grep -i armpi`.
5. `python3 main.py`, then open `http://<pi-ip>:8000`.

## First run checklist

1. `/goto 0 15 10`: check that the gripper tip ends up 15 cm in front of the
   base and 10 cm up. If a joint bends the wrong way, flip its sign in
   `SERVO_DIR` (config.py).
2. `/calib` with a block in view: follow the calibration steps in config.py.
3. `/goto X Y 7` over a block that `/calib` reported. The gripper should hover
   right above it.
4. Edit `LOCATIONS` and `DEFAULT_DESTINATION` to match your mat.

Set `ARMPI_DRY_RUN=1` to print servo commands instead of moving the arm.

## Credits

`Board.py`, `BusServoCmd.py`, `Camera.py`, `MjpgServer.py`, `InverseKinematics.py`,
`Transform.py`, `PID.py`, `Sonar.py`, `ActionGroupControl.py`, `ArmPi.py` and
`LABConfig.py` come from (or are adapted from) Hiwonder's ArmPi SDK, with
changes for Raspberry Pi 5 compatibility. They remain under Hiwonder's terms.
