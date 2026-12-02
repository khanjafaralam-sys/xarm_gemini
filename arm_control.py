#!/usr/bin/env python3
# encoding: utf-8
"""
Inverse kinematics + servo pulse mapping + low-level motion for the ArmPi.

Joint naming follows InverseKinematics.py:
    theta6 -> base rotation       (servo 6)
    theta5 -> shoulder            (servo 5)
    theta4 -> elbow               (servo 4)
    theta3 -> wrist pitch         (servo 3)
Servo 2 rotates the gripper about its own axis, servo 1 opens/closes it.
"""
import math
import os
import threading

import config
from InverseKinematics import IK

if os.environ.get("ARMPI_DRY_RUN"):
    class _DryBoard:
        @staticmethod
        def setBusServoPulse(servo_id, pulse, use_time):
            print("[dry-run] servo %d -> %d in %d ms" % (servo_id, pulse, use_time))
    Board = _DryBoard()
else:
    import Board

try:
    from Transform import getAngle   # gripper yaw from block rotation
except Exception:
    getAngle = None


class ArmController:
    def __init__(self):
        self.ik = IK('arm')
        # CRITICAL GEOMETRY: override the SDK defaults (l1=6.10, l4=16.65).
        self.ik.setLinkLength(L1=config.L1, L2=config.L2,
                              L3=config.L3, L4=config.L4)
        links = self.ik.getLinkLength()
        assert (links["L1"], links["L2"], links["L3"], links["L4"]) == \
            (config.L1, config.L2, config.L3, config.L4), links

        self._bus = threading.Lock()   # one writer on the servo bus at a time
        self.pulses = {}               # last commanded pulse per servo
        self.position = None
        self.pitch = None

    # ---- maths ---------------------------------------------------------------
    @staticmethod
    def angles_to_pulses(a):
        """
        Map IK joint angles (degrees) to 0..1000 bus-servo pulses.
        500 is the servo centre; 1000 pulses = 240 degrees. At 500/500/500 the
        arm points straight up (theta3 = theta4 = 0, theta5 = 90).
        Returns None if any joint is outside its safe pulse window.
        """
        k = config.PULSE_PER_DEG
        c = config.PULSE_CENTER
        d = config.SERVO_DIR

        theta6 = a["theta6"]
        # Base: theta6 = 90 deg (straight ahead along +Y) -> 500. Angles past
        # -120 deg wrap around through the back of the turntable.
        if theta6 < -120.0:
            theta6 += 360.0

        raw = {
            config.SERVO_WRIST:    c + d[config.SERVO_WRIST] * a["theta3"] * k,
            config.SERVO_ELBOW:    c + d[config.SERVO_ELBOW] * a["theta4"] * k,
            config.SERVO_SHOULDER: c + d[config.SERVO_SHOULDER] * (90.0 - a["theta5"]) * k,
            config.SERVO_BASE:     c + d[config.SERVO_BASE] * (90.0 - theta6) * k,
        }
        out = {}
        for sid, p in raw.items():
            p = int(round(p)) + config.SERVO_TRIM[sid]
            lo, hi = config.SERVO_LIMITS[sid]
            if not lo <= p <= hi:
                return None
            out[sid] = p
        return out

    def _pitch_candidates(self, pitch, allow_fallback):
        yield pitch
        if not (allow_fallback and config.PITCH_FALLBACK):
            return
        step = config.PITCH_STEP if config.PITCH_LIMIT > pitch else -config.PITCH_STEP
        a = pitch + step
        while (step > 0 and a <= config.PITCH_LIMIT) or (step < 0 and a >= config.PITCH_LIMIT):
            yield a
            a += step

    def solve(self, xyz, pitch=config.PICK_PITCH, allow_fallback=True):
        """
        IK for gripper tip at xyz (cm). Tries `pitch` first (default -90,
        top-down), then shallower pitches if allowed.
        Returns (pitch_used, angles, pulses) or None if unreachable.
        """
        for alpha in self._pitch_candidates(pitch, allow_fallback):
            angles = self.ik.getRotationAngle(tuple(xyz), alpha)
            if not angles:
                continue
            pulses = self.angles_to_pulses(angles)
            if pulses:
                return alpha, angles, pulses
        return None

    def common_pitch(self, points, pitch=config.PICK_PITCH):
        """
        One pitch that reaches every point (e.g. hover + grasp), so the
        gripper descends straight instead of swinging between waypoints.
        """
        for alpha in self._pitch_candidates(pitch, True):
            if all(self.solve(p, alpha, allow_fallback=False) for p in points):
                return alpha
        return None

    # ---- motion --------------------------------------------------------------
    def _duration(self, pulses):
        if not self.pulses:
            return config.MAX_MOVE_MS
        delta = max(abs(p - self.pulses.get(sid, p)) for sid, p in pulses.items())
        return int(min(config.MAX_MOVE_MS,
                       max(config.MIN_MOVE_MS, delta * config.MS_PER_PULSE)))

    def move_to(self, xyz, pitch=config.PICK_PITCH, duration_ms=None,
                allow_fallback=True):
        """
        Command the arm to xyz. Returns the move time in ms (caller waits),
        or None if unreachable. Non-blocking: servos interpolate on their own.
        """
        sol = self.solve(xyz, pitch, allow_fallback)
        if sol is None:
            return None
        alpha, _, pulses = sol
        t = duration_ms or self._duration(pulses)
        with self._bus:
            for sid in (config.SERVO_BASE, config.SERVO_SHOULDER,
                        config.SERVO_ELBOW, config.SERVO_WRIST):
                Board.setBusServoPulse(sid, pulses[sid], t)
        self.pulses.update(pulses)
        self.position, self.pitch = tuple(xyz), alpha
        return t

    def gripper(self, open_):
        p = config.GRIPPER_OPEN if open_ else config.GRIPPER_CLOSED
        with self._bus:
            Board.setBusServoPulse(config.SERVO_GRIPPER, p, config.GRIPPER_MS)
        return config.GRIPPER_MS

    def wrist_rotation(self, pulse):
        pulse = int(max(0, min(1000, pulse)))
        with self._bus:
            Board.setBusServoPulse(config.SERVO_WRIST_ROT, pulse, config.GRIPPER_MS)
        return config.GRIPPER_MS

    @staticmethod
    def wrist_pulse_for(x, y, block_angle):
        """Gripper yaw that squares the fingers with the block's edges."""
        if getAngle is None:
            return config.WRIST_ROT_CENTER
        return getAngle(x, y, block_angle)

    def home(self):
        t = self.move_to(config.HOME_XYZ, config.HOME_PITCH)
        if t is None:
            raise RuntimeError("HOME_XYZ %s is unreachable; fix config.py"
                               % (config.HOME_XYZ,))
        return max(t, self.wrist_rotation(config.WRIST_ROT_CENTER))
