# xarm_gemini — Hiwonder ArmPi (xArm 1S) Gemini pick-and-place

Natural-language commands → Gemini JSON intent → vision → IK → bus servos.
Entry point `main.py`. All tunables are in `config.py`.

## Hardware-verified constraints: never overwrite or revert

These were found by testing on the physical robot. Start every change from
these values, and never regenerate `config.py` with the old defaults.

1. **Servo directions:** `SERVO_DIR = {3: -1, 4: -1, 5: 1, 6: 1}`.
   Without this the arm twists under the base plate and folds backward.
   Code naming: 3 = wrist pitch (theta3), 4 = elbow (theta4),
   5 = shoulder (theta5), 6 = base (theta6).
2. **Required config variables** (missing ones caused `AttributeError` on the Pi):
   - `PICK_PITCH = -90.0`
   - `PLACE_PITCH = -90.0`
   - `WRIST_ROT_CENTER = 500`
   - `PITCH_FALLBACK = True`: needed, because only spots within about 15 cm can be
     reached straight down. Every other mat spot needs a shallower pitch.
3. **Link lengths (cm):** `L1 = 6.99`, `L2 = 10.16`, `L3 = 9.64`, `L4 = 16.35`.
4. **Mat layout** (cm; origin = base centre at mat level, +X right,
   +Y forward, +Z up):

   | Name | X, Y, Z |
   |---|---|
   | `spot_1` / `zone_1` | -10.0, 12.0, 2.0 |
   | `spot_2` / `zone_2` | -10.0, 17.0, 2.0 |
   | `spot_3` / `zone_3` | -10.0, 22.0, 2.0 |
   | `red_zone` | 18.0, 10.0, 2.0 |
   | `green_zone` | 18.0, 15.0, 2.0 |
   | `blue_zone` | 18.0, 20.0, 2.0 |
   | `left_shelf` | -20.0, 15.0, 10.0 |

5. **Execution:** always run `sudo python3 main.py`. lgpio raises
   `FileNotFoundError: .lgd-nfy-3` without root. Don't try to bypass it; assume
   root. Python packages (e.g. `google-generativeai`) must therefore be
   importable by root's `python3`.

## Paths on the Pi

- App scripts: `~/xarm_gemini`
- Hiwonder SDK: `/home/xarm/ArmPi/HiwonderSDK` and `/home/xarm/ArmPi/ArmIK`
  (added to `sys.path` by `config.py` via `ARMPI_ROOT`)

## Testing off the robot

`ARMPI_DRY_RUN=1` prints servo commands instead of driving the bus. It is
useful for checking IK reachability on a PC (`py` on this Windows machine).
