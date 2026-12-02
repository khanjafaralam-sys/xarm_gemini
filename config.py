#!/usr/bin/env python3
# encoding: utf-8
"""
Central configuration for the Gemini-driven ArmPi pick-and-place app.

Everything you are likely to tune (API key, link lengths, servo mapping,
named locations, camera calibration) lives here.

Coordinate frame used everywhere (same as Hiwonder's ArmIK / Transform.py):
    origin (0,0,0) = centre of the base turntable, at mat level
    +X = to the robot's right (as seen from behind the arm, looking at the mat)
    +Y = forward, away from the base, towards the camera's field of view
    +Z = up
All units are centimetres.
"""
import os
import sys

# ---------------------------------------------------------------------------
# SDK paths
# ---------------------------------------------------------------------------
# The app folder comes first so the Pi-5 compatible Board.py / BusServoCmd.py
# you copied next to main.py win over the stock ones. The Hiwonder tree is
# appended so Camera.py can find CameraCalibration/, LABConfig.py, etc.
APP_DIR = os.path.dirname(os.path.abspath(__file__))
ARMPI_ROOT = os.environ.get("ARMPI_ROOT", "/home/xarm/ArmPi")

if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)
for _p in (ARMPI_ROOT,
           os.path.join(ARMPI_ROOT, "HiwonderSDK"),
           os.path.join(ARMPI_ROOT, "ArmIK")):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.append(_p)

# ---------------------------------------------------------------------------
# Gemini
# ---------------------------------------------------------------------------
# The key is never stored in code. It is read from the GEMINI_API_KEY
# environment variable, or else from a `.env` file next to this script
# (copy .env.example to .env). The .env file is git-ignored. It is read
# directly because `sudo python3 main.py` drops the caller's environment.
def _read_dotenv(path):
    values = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return values


_DOTENV = _read_dotenv(os.path.join(APP_DIR, ".env"))
GEMINI_API_KEY = (os.environ.get("GEMINI_API_KEY")
                  or _DOTENV.get("GEMINI_API_KEY", ""))
# "-latest" alias tracks Google's current model, so retirements of a pinned
# version (gemini-2.5-flash already 404s) don't break the app. Flash-Lite is
# plenty for short JSON parsing and answers in ~1-2 s; full Flash can take
# >20 s. Free tier allows only a few requests per minute per model.
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")
GEMINI_TIMEOUT_S = 30

# ---------------------------------------------------------------------------
# Web UI
# ---------------------------------------------------------------------------
WEB_UI_PORT = 8000   # http://<pi-ip>:8000  -> command page
MJPG_PORT = 8080     # fixed inside MjpgServer.py -> raw video stream

# ---------------------------------------------------------------------------
# Arm geometry (calibrated link lengths, cm)
# ---------------------------------------------------------------------------
L1 = 6.99    # base plate centre -> shoulder (servo 5) axis
L2 = 10.16   # shoulder (servo 5) -> elbow (servo 4)
L3 = 9.64    # elbow (servo 4) -> wrist (servo 3)
L4 = 16.35   # wrist (servo 3) -> gripper tip (fingers closed)

# Approach pitch: angle between the gripper and the horizontal plane.
# -90 = gripper pointing straight down (top-down grasp).
PICK_PITCH = -90.0
PLACE_PITCH = -90.0
# With L4 = 16.35 cm a vertical gripper can only reach ~16 cm from the base
# at block height. If -90 has no solution we search progressively shallower
# pitches (like Hiwonder's setPitchRangeMoving) down to PITCH_LIMIT.
# Set PITCH_FALLBACK = False to forbid anything except a pure top-down grasp.
PITCH_FALLBACK = True
PITCH_LIMIT = 0.0
PITCH_STEP = 1.0

# ---------------------------------------------------------------------------
# Bus servos
# ---------------------------------------------------------------------------
SERVO_GRIPPER = 1
SERVO_WRIST_ROT = 2
SERVO_WRIST = 3      # theta3
SERVO_ELBOW = 4      # theta4
SERVO_SHOULDER = 5   # theta5
SERVO_BASE = 6       # theta6

# LX-15D / LX-225 bus servos: 0..1000 pulse spans 240 degrees, 500 = centre.
PULSE_PER_DEG = 1000.0 / 240.0
PULSE_CENTER = 500

# Direction of each joint (+1 / -1). Verified on the real arm: servos 3 and 4
# must be inverted, otherwise the arm folds backward under the base plate.
# Do not change without re-testing on hardware.
SERVO_DIR = {3: -1, 4: -1, 5: 1, 6: 1}
# Extra trim in pulses, applied after the mapping (use for small offsets that
# you did not save as servo deviations).
SERVO_TRIM = {SERVO_WRIST: 0, SERVO_ELBOW: 0, SERVO_SHOULDER: 0, SERVO_BASE: 0}
# Safe pulse windows. Servo 3's lower bound matches Hiwonder's ArmIK (+60).
SERVO_LIMITS = {
    SERVO_WRIST: (60, 1000),
    SERVO_ELBOW: (0, 1000),
    SERVO_SHOULDER: (0, 1000),
    SERVO_BASE: (0, 1000),
}

GRIPPER_CLOSED = 500     # pulse that grips a 3 cm cube (Hiwonder default)
GRIPPER_OPEN = 220       # 500 - 280, as in Hiwonder's ColorSorting.py
WRIST_ROT_CENTER = 500

MS_PER_PULSE = 2.0       # move duration = biggest pulse change * this
MIN_MOVE_MS = 400
MAX_MOVE_MS = 2500
GRIPPER_MS = 500

# ---------------------------------------------------------------------------
# Motion plan
# ---------------------------------------------------------------------------
# Standby pose: arm tucked up near the base, out of the fixed camera's view.
HOME_XYZ = (0.0, 10.0, 10.0)
HOME_PITCH = -30.0

PICK_Z = 2.0            # gripper-tip height when grasping a 3 cm cube
APPROACH_DZ = 5.0       # hover this far above pick/place points
SETTLE_S = 0.3          # extra wait after each move

# ---------------------------------------------------------------------------
# Named locations (what Gemini maps keywords onto) - measured on the real mat.
# spot_N and zone_N are aliases for the same point.
# ---------------------------------------------------------------------------
LOCATIONS = {
    "spot_1":     [-10.0, 12.0, 2.0],
    "zone_1":     [-10.0, 12.0, 2.0],
    "spot_2":     [-10.0, 17.0, 2.0],
    "zone_2":     [-10.0, 17.0, 2.0],
    "spot_3":     [-10.0, 22.0, 2.0],
    "zone_3":     [-10.0, 22.0, 2.0],
    "red_zone":   [18.0, 10.0, 2.0],
    "green_zone": [18.0, 15.0, 2.0],
    "blue_zone":  [18.0, 20.0, 2.0],
    "left_shelf": [-20.0, 15.0, 10.0],
}

# Colours the app may pick (black/white from LABConfig match the mat itself).
SORTABLE_COLORS = ["red", "green", "blue"]

# Where each colour goes in sort_all mode or when no destination is given.
DEFAULT_DESTINATION = {
    "red": "red_zone",
    "green": "green_zone",
    "blue": "blue_zone",
}

# Safety envelope for any destination Gemini returns.
WORKSPACE_MAX_RADIUS = 28.0
WORKSPACE_Z = (0.0, 20.0)

# ---------------------------------------------------------------------------
# Vision
# ---------------------------------------------------------------------------
IMAGE_SIZE = (640, 480)
MIN_CONTOUR_AREA = 2500       # px^2 at 640x480; smaller blobs are noise
STABLE_FRAMES = 15            # consecutive frames the block must hold still
STABLE_TOL_CM = 0.5           # max wobble (cm) to count as "still"
SEARCH_TIMEOUT_S = 10.0       # give up looking for a single colour
CLEAR_TIMEOUT_S = 4.0         # sort_all: workspace empty this long = done
SORT_MAX_OBJECTS = 20         # safety cap per sort_all command
EXCLUDE_RADIUS_CM = 4.0       # ignore blocks already sitting on a drop point

# ---- Pixel -> cm calibration ---------------------------------------------
# The camera is fixed above the mat looking down, so a linear model is enough:
#
#     X_cm = (u - IMAGE_CENTER_U) * CM_PER_PX_X + X_OFFSET_CM
#     Y_cm = (IMAGE_CENTER_V - v) * CM_PER_PX_Y + IMAGE_CENTER_DISTANCE_CM
#
# (u, v) = pixel column/row of the block centre in the 640x480 image.
# Image rows grow downward but +Y grows away from the base, hence the flip.
#
# How to calibrate (use the `/calib` command, which prints the pixel centre
# of whatever block is in view):
#   1. CM_PER_PX_X: put a block at X=-10, Y=20 and read u1; move it to X=+10,
#      Y=20 and read u2.  CM_PER_PX_X = 20.0 / (u2 - u1)
#   2. CM_PER_PX_Y: put a block at X=0, Y=15 (v1) then X=0, Y=25 (v2).
#      CM_PER_PX_Y = 10.0 / (v1 - v2)
#   3. IMAGE_CENTER_DISTANCE_CM: slide a block along X=0 until /calib shows
#      v ~= 240 and measure its distance from the base centre with a ruler.
#   4. X_OFFSET_CM: with the block on the base's centre line (X=0), the
#      reported X should be 0; put the reported value here with opposite sign.
#   5. Verify: `/goto X Y 7` over a block should hover the gripper over it.
#
# If USE_FACTORY_MAP_PARAM is True and Hiwonder's CameraCalibration/map_param
# file exists, its cm-per-pixel value is used for both axes instead of the two
# CM_PER_PX constants (your offsets below still apply).
USE_FACTORY_MAP_PARAM = True
IMAGE_CENTER_U = 320
IMAGE_CENTER_V = 240
CM_PER_PX_X = 0.045
CM_PER_PX_Y = 0.045
IMAGE_CENTER_DISTANCE_CM = 20.0   # base centre -> point under image centre
X_OFFSET_CM = 0.0
