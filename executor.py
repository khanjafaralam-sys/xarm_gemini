#!/usr/bin/env python3
# encoding: utf-8
"""
Command-driven task executor.

Runs in its own thread so the main thread keeps feeding camera frames to the
MJPG stream while the arm moves (same split as ArmPi.py: the main loop only
does vision + display, long-running work happens elsewhere).

Pipeline per intent:
    home -> detect & classify (wait for a stable block) -> pick -> place
    -> home -> (sort_all: repeat until the workspace is clear)
"""
import queue
import threading
import time
from collections import deque

import config


class TaskAborted(Exception):
    pass


class EventLog:
    """Thread-safe ring buffer shown in the web UI and echoed to stdout."""

    def __init__(self, size=200):
        self._lock = threading.Lock()
        self._items = deque(maxlen=size)
        self._seq = 0

    def __call__(self, msg):
        line = time.strftime("%H:%M:%S ") + msg
        print(line, flush=True)
        with self._lock:
            self._seq += 1
            self._items.append((self._seq, line))

    def since(self, seq=0):
        with self._lock:
            return [{"id": i, "text": t} for i, t in self._items if i > seq]


class TaskExecutor(threading.Thread):
    def __init__(self, arm, vision, log):
        super().__init__(daemon=True, name="executor")
        self.arm = arm
        self.vision = vision
        self.log = log
        self.tasks = queue.Queue()
        self.abort = threading.Event()
        self.state = "starting"
        self.current = None

    # ---- public API (any thread) ---------------------------------------------
    def submit(self, intent):
        self.tasks.put(intent)

    def stop(self):
        """Abort the running task and drop anything queued."""
        self.abort.set()
        try:
            while True:
                self.tasks.get_nowait()
        except queue.Empty:
            pass

    def busy(self):
        return self.current is not None or not self.tasks.empty()

    # ---- thread body ---------------------------------------------------------
    def run(self):
        while True:
            intent = self.tasks.get()
            self.abort.clear()
            self.current = intent
            try:
                action = intent["action"]
                if action == "home":
                    self._home()
                elif action == "move":
                    self._run_move(intent)
                elif action == "sort_all":
                    self._run_sort(intent)
                else:
                    self.log("Nothing to do for action %r" % action)
            except TaskAborted:
                self.log("Task aborted.")
                self._safe_home()
            except Exception as e:
                self.log("Task failed: %s" % e)
                self._safe_home()
            finally:
                self.vision.set_targets([])
                self.vision.status_text = ""
                self.current = None
                self._set_state("idle - waiting for a command")

    # ---- helpers -------------------------------------------------------------
    def _set_state(self, s):
        self.state = s
        self.vision.status_text = s

    def _check(self):
        if self.abort.is_set():
            raise TaskAborted()

    def _wait(self, ms):
        """Sleep while servos move, but react to stop within 50 ms."""
        end = time.time() + ms / 1000.0 + config.SETTLE_S
        while time.time() < end:
            self._check()
            time.sleep(0.05)

    def _move(self, xyz, pitch):
        t = self.arm.move_to(xyz, pitch, allow_fallback=False)
        if t is None:
            raise RuntimeError("unreachable waypoint %s at pitch %.0f" % (xyz, pitch))
        self._wait(t)

    def _home(self):
        self._set_state("homing")
        self._wait(self.arm.home())
        self._wait(self.arm.gripper(open_=False))

    def _safe_home(self):
        self.abort.clear()
        try:
            self._home()
        except Exception as e:
            self.log("Could not return home: %s" % e)

    def _destinations(self):
        return [v for v in config.LOCATIONS.values()]

    def _detect(self, colors, timeout_s):
        """
        Detect & classify: watch the stream until one block of `colors` has
        held still for STABLE_FRAMES frames. Returns the detection or None.
        """
        self._set_state("searching for %s" % "/".join(colors))
        self.vision.set_targets(colors)
        start = time.time()
        while True:
            self._check()
            det = self.vision.stable_detection()
            if det:
                self.vision.set_targets([])     # arm is about to block the view
                return det
            elapsed = time.time() - start
            # Give up when nothing has been seen for a while, or when a block
            # keeps jittering and never settles.
            if (elapsed > timeout_s and self.vision.seconds_since_seen() >
                    min(timeout_s, config.CLEAR_TIMEOUT_S)) or elapsed > 3 * timeout_s:
                self.vision.set_targets([])
                return None
            time.sleep(0.05)

    def _pick_and_place(self, det, dest):
        x, y = det["x"], det["y"]
        dx, dy, dz = dest
        hover = (x, y, config.PICK_Z + config.APPROACH_DZ)
        grasp = (x, y, config.PICK_Z)
        drop_hover = (dx, dy, dz + config.APPROACH_DZ)
        drop = (dx, dy, dz)

        # Plan both legs before touching a servo.
        pick_pitch = self.arm.common_pitch([hover, grasp])
        place_pitch = self.arm.common_pitch([drop_hover, drop])
        if pick_pitch is None:
            self.log("%s block at (%.1f, %.1f) is out of reach - skipping."
                     % (det["color"], x, y))
            return False
        if place_pitch is None:
            raise RuntimeError("destination %s is unreachable" % (dest,))
        if pick_pitch != config.PICK_PITCH:
            self.log("Top-down (%.0f) unreachable here; using pitch %.0f."
                     % (config.PICK_PITCH, pick_pitch))

        self._set_state("picking %s at (%.1f, %.1f)" % (det["color"], x, y))
        self._wait(max(self.arm.gripper(open_=True),
                       self.arm.wrist_rotation(
                           self.arm.wrist_pulse_for(x, y, det["angle"]))))
        self._move(hover, pick_pitch)            # above block at Z+5
        self._move(grasp, pick_pitch)            # lower
        self._wait(self.arm.gripper(open_=False))  # close
        self._move(hover, pick_pitch)            # lift

        self._set_state("placing %s at (%.1f, %.1f, %.1f)" % (det["color"], dx, dy, dz))
        self._wait(self.arm.wrist_rotation(config.WRIST_ROT_CENTER))
        self._move(drop_hover, place_pitch)
        self._move(drop, place_pitch)
        self._wait(self.arm.gripper(open_=True))  # release
        self._move(drop_hover, place_pitch)
        self.log("Placed %s block at %s." % (det["color"], list(dest)))
        return True

    # ---- tasks ---------------------------------------------------------------
    def _run_move(self, intent):
        color = intent["target_color"]
        dest = intent["destination_coords"]
        self.vision.set_exclusions(self._destinations())
        self._home()
        det = self._detect([color], config.SEARCH_TIMEOUT_S)
        if det is None:
            self.log("No %s object found." % color)
            return
        self.log("Found %s at (%.1f, %.1f) cm [pixel %.0f, %.0f]."
                 % (color, det["x"], det["y"], det["u"], det["v"]))
        self._pick_and_place(det, dest)
        self._home()

    def _run_sort(self, intent):
        colors = [intent["target_color"]] if intent.get("target_color") \
            else list(config.SORTABLE_COLORS)
        fixed_dest = intent.get("destination_coords")
        self.vision.set_exclusions(self._destinations())
        moved = 0
        for _ in range(config.SORT_MAX_OBJECTS):
            self._home()
            det = self._detect(colors, config.CLEAR_TIMEOUT_S)
            if det is None:
                self.log("Workspace clear - sorted %d object(s)." % moved)
                return
            dest = fixed_dest or config.LOCATIONS[config.DEFAULT_DESTINATION[det["color"]]]
            self.log("Found %s at (%.1f, %.1f) cm -> %s."
                     % (det["color"], det["x"], det["y"], list(dest)))
            if self._pick_and_place(det, dest):
                moved += 1
            else:
                # Ignore that block from now on, or we'd loop on it forever.
                self.vision.add_exclusion((det["x"], det["y"]))
        self._home()
        self.log("Stopped after %d objects (SORT_MAX_OBJECTS)." % config.SORT_MAX_OBJECTS)
