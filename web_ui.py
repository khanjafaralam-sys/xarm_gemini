#!/usr/bin/env python3
# encoding: utf-8
"""
Tiny web UI: live MJPG stream (served by MjpgServer.py on :8080) plus a text
box that posts natural-language commands. Standard library only.

    GET  /              -> the page
    GET  /stream        -> MJPG stream relayed from :8080 (same origin, so
                           browsers/blockers that refuse a second port still work)
    GET  /api/status    -> {"state", "busy", "log": [...]}
    POST /api/command   -> {"text": "..."}  -> intent / result JSON
    POST /api/stop      -> abort current task
"""
import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import config

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ArmPi Commander</title>
<style>
  :root { --bg:#f6f7f9; --card:#fff; --ink:#1d2330; --mute:#667085; --line:#d9dde3;
          --accent:#2563eb; --stop:#dc2626; }
  @media (prefers-color-scheme: dark) {
    :root { --bg:#12151b; --card:#1b2029; --ink:#e7e9ee; --mute:#98a2b3; --line:#2c3340; }
  }
  * { box-sizing:border-box; }
  body { margin:0; font:15px/1.45 system-ui, sans-serif; background:var(--bg); color:var(--ink); }
  main { max-width:1100px; margin:0 auto; padding:16px; display:grid; gap:16px;
         grid-template-columns: minmax(0,3fr) minmax(0,2fr); }
  @media (max-width: 820px) { main { grid-template-columns: 1fr; } }
  .card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px; }
  h1 { font-size:18px; margin:0 0 10px; }
  img { width:100%%; border-radius:6px; background:#000; aspect-ratio:4/3; display:block; }
  #state { margin-top:8px; color:var(--mute); }
  form { display:flex; gap:8px; }
  input { flex:1; min-width:0; padding:10px; border:1px solid var(--line); border-radius:8px;
          background:var(--bg); color:var(--ink); font:inherit; }
  button { padding:10px 14px; border:0; border-radius:8px; font:inherit; cursor:pointer;
           background:var(--accent); color:#fff; }
  button.stop { background:var(--stop); width:100%%; margin-top:8px; }
  button:disabled { opacity:.5; cursor:wait; }
  .chips { display:flex; flex-wrap:wrap; gap:6px; margin:10px 0; }
  .chip { background:transparent; color:var(--accent); border:1px solid var(--line); padding:4px 10px; font-size:13px; }
  pre { margin:0; white-space:pre-wrap; word-break:break-word; font-size:13px; }
  #intent { min-height:3em; color:var(--mute); }
  #log { height:300px; overflow:auto; color:var(--mute); }
  h2 { font-size:14px; margin:14px 0 6px; }
</style></head>
<body><main>
  <section class="card">
    <h1>Camera</h1>
    <img id="cam" alt="Live camera stream">
    <div id="state">connecting...</div>
  </section>
  <section class="card">
    <h1>Command</h1>
    <form id="f"><input id="t" placeholder="e.g. Move the red block to spot 1" autocomplete="off">
      <button id="go">Send</button></form>
    <div class="chips">
      <button class="chip">Move the red block to spot 1</button>
      <button class="chip">Pick up the blue object and drop it at zone 2</button>
      <button class="chip">Put the green block on the left shelf</button>
      <button class="chip">Sort all blocks</button>
      <button class="chip">/calib</button>
      <button class="chip">/home</button>
    </div>
    <button class="stop" id="stop">STOP</button>
    <h2>Last intent</h2><pre id="intent">-</pre>
    <h2>Log</h2><pre id="log"></pre>
  </section>
</main>
<script>
const $ = id => document.getElementById(id);
$("cam").src = "/stream";
async function send(text) {
  if (!text.trim()) return;
  $("go").disabled = true; $("intent").textContent = "asking Gemini...";
  try {
    const r = await fetch("/api/command", {method:"POST", headers:{"Content-Type":"application/json"},
                                           body: JSON.stringify({text})});
    $("intent").textContent = JSON.stringify(await r.json(), null, 2);
  } catch (e) { $("intent").textContent = "error: " + e; }
  $("go").disabled = false;
}
$("f").onsubmit = e => { e.preventDefault(); send($("t").value); $("t").value = ""; };
document.querySelectorAll(".chip").forEach(b => b.onclick = () => send(b.textContent));
$("stop").onclick = () => fetch("/api/stop", {method:"POST"});
let last = 0;
async function poll() {
  try {
    const s = await (await fetch("/api/status?since=" + last)).json();
    $("state").textContent = "State: " + s.state;
    const log = $("log");
    for (const l of s.log) { log.textContent += l.text + "\\n"; last = l.id; }
    if (s.log.length) log.scrollTop = log.scrollHeight;
  } catch (e) { $("state").textContent = "disconnected"; }
  setTimeout(poll, 1000);
}
poll();
</script></body></html>
""" % {"mjpg": config.MJPG_PORT}


def make_handler(on_command, on_stop, get_status):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):   # keep the console for the event log
            pass

        def _json(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _relay_stream(self):
            url = "http://127.0.0.1:%d/?action=stream" % config.MJPG_PORT
            try:
                upstream = urllib.request.urlopen(url, timeout=10)
            except OSError as e:
                return self._json({"error": "video stream unavailable: %s" % e}, 502)
            self.send_response(200)
            self.send_header("Content-Type", upstream.headers.get("Content-Type"))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            try:
                while True:
                    chunk = upstream.read1(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            except OSError:      # viewer closed the tab, or camera stalled
                pass
            finally:
                upstream.close()

        def do_GET(self):
            if self.path == "/" or self.path.startswith("/index"):
                body = PAGE.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path.startswith("/stream"):
                self._relay_stream()
            elif self.path.startswith("/api/status"):
                since = 0
                if "since=" in self.path:
                    try:
                        since = int(self.path.split("since=")[1].split("&")[0])
                    except ValueError:
                        pass
                self._json(get_status(since))
            else:
                self._json({"error": "not found"}, 404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return self._json({"error": "bad JSON"}, 400)
            if self.path == "/api/command":
                self._json(on_command(str(data.get("text", ""))))
            elif self.path == "/api/stop":
                on_stop()
                self._json({"ok": True})
            else:
                self._json({"error": "not found"}, 404)

    return Handler


def start_web_ui(on_command, on_stop, get_status, port=config.WEB_UI_PORT):
    server = ThreadingHTTPServer(("", port),
                                 make_handler(on_command, on_stop, get_status))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True,
                     name="web-ui").start()
    return server
