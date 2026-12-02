#!/usr/bin/env python3
# encoding: utf-8
"""
Colour-block detection + pixel -> arm-frame (cm) mapping.

process(frame) runs in the main thread on every camera frame (like ArmPi.py),
draws an overlay for the MJPG stream and records the current detection.
The executor thread only reads results through the lock-protected getters.
"""
import math
import threading
import time
from collections import deque

import cv2
import numpy as np

import config
from LABConfig import color_range

DRAW_BGR = {"red": (0, 0, 255), "green": (0, 200, 0), "blue": (255, 0, 0)}
_KERNEL = np.ones((6, 6), np.uint8)


def _load_factory_map_param():
    """cm-per-pixel from Hiwonder's camera calibration, if it exists."""
    try:
        from CameraCalibration.CalibrationConfig import map_param_path
        return float(np.load(map_param_path + ".npz")["map_param"])
    except Exception:
        return None


class PixelMapper:
    """
    Linear pixel -> cm model (see the calibration notes in config.py):

        X_cm = (u - IMAGE_CENTER_U) * cm_per_px_x + X_OFFSET_CM
        Y_cm = (IMAGE_CENTER_V - v) * cm_per_px_y + IMAGE_CENTER_DISTANCE_CM
    """

    def __init__(self):
        self.cm_per_px_x = config.CM_PER_PX_X
        self.cm_per_px_y = config.CM_PER_PX_Y
        self.source = "config.py"
        if config.USE_FACTORY_MAP_PARAM:
            factory = _load_factory_map_param()
            if factory:
                self.cm_per_px_x = self.cm_per_px_y = factory
                self.source = "CameraCalibration map_param"

    def to_world(self, u, v, size):
        # Rescale to the 640x480 frame the calibration was done on.
        u = u * config.IMAGE_SIZE[0] / size[0]
        v = v * config.IMAGE_SIZE[1] / size[1]
        x = (u - config.IMAGE_CENTER_U) * self.cm_per_px_x + config.X_OFFSET_CM
        y = ((config.IMAGE_CENTER_V - v) * self.cm_per_px_y
             + config.IMAGE_CENTER_DISTANCE_CM)
        return round(x, 2), round(y, 2)


class Vision:
    def __init__(self):
        self.mapper = PixelMapper()
        self._lock = threading.Lock()
        self._targets = []            # colours to look for; [] = idle
        self._exclusions = []         # [(x, y)] world points to ignore
        self._history = deque(maxlen=config.STABLE_FRAMES)
        self._latest = None           # last raw detection (any stability)
        self._last_seen = 0.0
        self.status_text = ""

    # ---- control (called from executor / UI threads) -----------------------
    def set_targets(self, colors):
        with self._lock:
            self._targets = list(colors)
            self._history.clear()
            self._latest = None
            self._last_seen = time.time()

    def set_exclusions(self, points):
        with self._lock:
            self._exclusions = [tuple(p[:2]) for p in points]

    def add_exclusion(self, point):
        with self._lock:
            self._exclusions.append(tuple(point[:2]))

    def latest(self):
        with self._lock:
            return dict(self._latest) if self._latest else None

    def seconds_since_seen(self):
        with self._lock:
            return time.time() - self._last_seen

    def stable_detection(self):
        """Mean position once the same block has held still for N frames."""
        with self._lock:
            h = list(self._history)
        if len(h) < config.STABLE_FRAMES:
            return None
        if len({d["color"] for d in h}) != 1:
            return None
        xs = [d["x"] for d in h]
        ys = [d["y"] for d in h]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        if max(math.hypot(x - mx, y - my) for x, y in zip(xs, ys)) > config.STABLE_TOL_CM:
            return None
        last = h[-1]
        return {"color": last["color"], "x": round(mx, 2), "y": round(my, 2),
                "angle": last["angle"], "u": last["u"], "v": last["v"]}

    # ---- per-frame pipeline (main thread) ----------------------------------
    def _excluded(self, x, y):
        return any(math.hypot(x - ex, y - ey) < config.EXCLUDE_RADIUS_CM
                   for ex, ey in self._exclusions)

    def _find(self, lab, color, size):
        lo, hi = color_range[color]
        mask = cv2.inRange(lab, tuple(lo), tuple(hi))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, _KERNEL)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, _KERNEL)
        contours = cv2.findContours(mask, cv2.RETR_EXTERNAL,
                                    cv2.CHAIN_APPROX_NONE)[-2]
        best = None
        for c in contours:
            area = cv2.contourArea(c)
            if area < config.MIN_CONTOUR_AREA:
                continue
            rect = cv2.minAreaRect(c)
            (u, v), _, angle = rect
            x, y = self.mapper.to_world(u, v, size)
            if self._excluded(x, y):
                continue
            if best is None or area > best["area"]:
                best = {"color": color, "area": area, "u": round(u, 1),
                        "v": round(v, 1), "x": x, "y": y, "angle": angle,
                        "box": cv2.boxPoints(rect).astype(int)}
        return best

    def process(self, frame):
        size = (frame.shape[1], frame.shape[0])
        with self._lock:
            targets = list(self._targets)
            prev_color = self._history[-1]["color"] if self._history else None

        if targets:
            blur = cv2.GaussianBlur(frame, (11, 11), 11)
            lab = cv2.cvtColor(blur, cv2.COLOR_BGR2LAB)
            found = [d for d in (self._find(lab, c, size) for c in targets) if d]
            det = None
            if found:
                # Hysteresis: stick with the colour we were already tracking
                # so sort_all does not flip between two blocks.
                same = [d for d in found if d["color"] == prev_color]
                det = same[0] if same else max(found, key=lambda d: d["area"])
                col = DRAW_BGR.get(det["color"], (255, 255, 255))
                for d in found:
                    cv2.drawContours(frame, [d["box"]], -1,
                                     DRAW_BGR.get(d["color"], (255, 255, 255)), 2)
                cv2.circle(frame, (int(det["u"]), int(det["v"])), 4, col, -1)
                cv2.putText(frame, "%s (%.1f, %.1f)cm" % (det["color"], det["x"], det["y"]),
                            (int(det["u"]) - 60, int(det["v"]) - 15),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 2)
            with self._lock:
                if det is None:
                    self._history.clear()
                    self._latest = None
                else:
                    det.pop("box", None)
                    if self._history and self._history[-1]["color"] != det["color"]:
                        self._history.clear()
                    self._history.append(det)
                    self._latest = det
                    self._last_seen = time.time()
            looking = "looking for: " + ", ".join(targets)
        else:
            looking = "vision idle"

        # Image-centre crosshair: handy for IMAGE_CENTER_DISTANCE_CM calibration.
        cx, cy = config.IMAGE_CENTER_U * size[0] // 640, config.IMAGE_CENTER_V * size[1] // 480
        cv2.line(frame, (cx - 10, cy), (cx + 10, cy), (200, 200, 200), 1)
        cv2.line(frame, (cx, cy - 10), (cx, cy + 10), (200, 200, 200), 1)
        cv2.putText(frame, looking, (10, 20), cv2.FONT_HERSHEY_SIMPLEX,
                    0.55, (0, 255, 255), 2)
        if self.status_text:
            cv2.putText(frame, self.status_text, (10, size[1] - 12),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
        return frame
