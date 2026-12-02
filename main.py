#!/usr/bin/python3
# coding=utf8
"""
Prompt-driven autonomous pick-and-place for the Hiwonder ArmPi (xArm 1S).

Threads (mirrors ArmPi.py):
    main thread  : camera frame -> vision.process() -> MjpgServer.img_show
    mjpg-server  : MJPG stream on :8080            (MjpgServer.py)
    web-ui       : command page + JSON API on :8000 (web_ui.py)
    cli          : terminal prompt (optional)
    executor     : runs intents; the only thread that moves the arm

Usage:
    python3 main.py              # web UI + terminal prompt
    python3 main.py --no-cli     # web UI only (e.g. under systemd)

Typed text goes to Gemini. Lines starting with "/" are local commands that
skip Gemini (useful for calibration):
    /home                 go to standby
    /stop                 abort current task
    /calib                print the block currently in view (pixel + cm)
    /goto X Y Z [PITCH]   move gripper tip to X Y Z cm (default pitch -90)
    /open, /close         gripper
    /help
"""
import sys
import time
import argparse
import threading

import config                      # sets up sys.path for the SDK - import first

import cv2
import numpy as np

import Camera
import MjpgServer
from arm_control import ArmController
from executor import EventLog, TaskExecutor
from gemini_parser import parse_command
from vision import Vision
from web_ui import start_web_ui

if sys.version_info.major == 2:
    print('Please run this program with python3!')
    sys.exit(0)


class App:
    def __init__(self):
        self.log = EventLog()
        self.arm = ArmController()
        self.vision = Vision()
        self.executor = TaskExecutor(self.arm, self.vision, self.log)
        self.log("IK link lengths: %s" % self.arm.ik.getLinkLength())
        self.log("Pixel->cm scale from %s: %.4f x %.4f cm/px"
                 % (self.vision.mapper.source, self.vision.mapper.cm_per_px_x,
                    self.vision.mapper.cm_per_px_y))

    # ---- command routing (web UI and CLI share this) -------------------------
    def handle_text(self, text):
        text = text.strip()
        if not text:
            return {"error": "empty command"}
        if text.startswith("/"):
            return self._local(text)

        self.log("> " + text)
        intent = parse_command(text)
        if intent.get("error"):
            self.log(intent["error"] + " - used offline parser.")
        self.log("Intent: action=%s color=%s dest=%s %s"
                 % (intent["action"], intent["target_color"],
                    intent["destination_name"] or intent["destination_coords"],
                    intent["message"]))
        return self._dispatch(intent)

    def _dispatch(self, intent):
        action = intent["action"]
        if action == "stop":
            self.executor.stop()
        elif action == "unknown":
            pass
        else:
            if action != "home" and self.executor.busy():
                intent["queued"] = True
                self.log("Arm busy - command queued.")
            dest = intent.get("destination_coords")
            if dest and not self.arm.common_pitch(
                    [dest, (dest[0], dest[1], dest[2] + config.APPROACH_DZ)]):
                intent["action"] = "unknown"
                intent["message"] = "Destination %s is out of the arm's reach." % dest
                self.log(intent["message"])
                return intent
            self.executor.submit(intent)
        return intent

    def _local(self, text):
        parts = text[1:].split()
        cmd, args = (parts[0].lower(), parts[1:]) if parts else ("help", [])
        self.log("> " + text)
        if cmd == "home":
            return self._dispatch({"action": "home"})
        if cmd == "stop":
            self.executor.stop()
            return {"ok": True}
        if cmd in ("open", "close"):
            self.arm.gripper(open_=(cmd == "open"))
            return {"ok": True}
        if cmd == "calib":
            if self.executor.busy():
                return {"error": "arm busy"}
            self.vision.set_targets(config.SORTABLE_COLORS)
            time.sleep(1.0)
            det = self.vision.latest()
            self.vision.set_targets([])
            if det is None:
                msg = "No block in view."
            else:
                msg = ("%s block: pixel (u=%.1f, v=%.1f) -> world (X=%.2f, Y=%.2f) cm, "
                       "rect angle %.1f" % (det["color"], det["u"], det["v"],
                                            det["x"], det["y"], det["angle"]))
            self.log(msg)
            return {"calib": det, "message": msg}
        if cmd == "goto":
            if self.executor.busy():
                return {"error": "arm busy"}
            try:
                vals = [float(a) for a in args]
                xyz, pitch = vals[:3], (vals[3] if len(vals) > 3 else config.PICK_PITCH)
                assert len(xyz) == 3
            except (ValueError, AssertionError):
                return {"error": "usage: /goto X Y Z [PITCH]"}
            sol = self.arm.solve(xyz, pitch)
            if sol is None:
                self.log("(%s) unreachable." % xyz)
                return {"error": "unreachable"}
            alpha, angles, pulses = sol
            self.arm.move_to(xyz, alpha, allow_fallback=False)
            msg = "goto %s pitch %.0f -> angles %s -> pulses %s" % (
                xyz, alpha, {k: round(v, 1) for k, v in angles.items()}, pulses)
            self.log(msg)
            return {"message": msg}
        return {"message": __doc__.split("skip Gemini (useful for calibration):")[1]}

    def status(self, since=0):
        return {"state": self.executor.state, "busy": self.executor.busy(),
                "log": self.log.since(since)}

    # ---- terminal UI ---------------------------------------------------------
    def cli(self):
        print("Type a command (e.g. 'Sort all blocks'), /help, or Ctrl+C to quit.")
        while True:
            try:
                line = input("armpi> ")
            except EOFError:      # no terminal attached (systemd etc.)
                return
            res = self.handle_text(line)
            if res.get("error") or res.get("message"):
                print("  ", res.get("error") or res.get("message"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-cli", action="store_true", help="web UI only")
    args = ap.parse_args()

    app = App()

    threading.Thread(target=MjpgServer.startMjpgServer, daemon=True,
                     name="mjpg-server").start()
    start_web_ui(app.handle_text, app.executor.stop, app.status)
    app.log("Web UI on http://<pi-ip>:%d  (stream on :%d)"
            % (config.WEB_UI_PORT, config.MJPG_PORT))

    cam = Camera.Camera()
    cam.camera_open()

    app.executor.start()
    app.executor.submit({"action": "home"})

    if not args.no_cli:
        threading.Thread(target=app.cli, daemon=True, name="cli").start()

    loading = np.zeros((config.IMAGE_SIZE[1], config.IMAGE_SIZE[0], 3), np.uint8)
    cv2.putText(loading, "waiting for camera...", (180, 240),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)

    # Main loop: vision + display only, never blocks on the arm.
    try:
        while True:
            frame = cam.frame
            if frame is not None:
                MjpgServer.img_show = app.vision.process(frame.copy())
            else:
                MjpgServer.img_show = loading
            time.sleep(0.03)
    except KeyboardInterrupt:
        pass
    finally:
        app.executor.stop()
        cam.camera_close()
        print("bye")


if __name__ == "__main__":
    main()
