#!/usr/bin/env python3
# encoding: utf-8
"""
Natural-language command -> structured JSON intent, using Google Gemini.

Intent format returned by parse_command():
    {
        "action": "move" | "sort_all" | "home" | "stop" | "unknown",
        "target_color": "red" | "green" | "blue" | None,
        "destination_name": "left bin" | ... | None,
        "destination_coords": [x, y, z] | None,      # cm, arm base frame
        "message": "short confirmation / clarification",
        "source": "gemini" | "fallback",
    }
"""
import json
import math
import re

import config

try:
    import google.generativeai as genai
except ImportError:          # package missing: only the offline parser works
    genai = None

VALID_ACTIONS = ("move", "sort_all", "home", "stop", "unknown")

SYSTEM_PROMPT = """You translate natural-language commands for a desktop robot arm
(Hiwonder ArmPi) into a single JSON object. Reply with JSON only.

Coordinate frame (centimetres): origin = centre of the arm's base at table level,
+x = robot's right, +y = forward away from the base, +z = up.

Colours the robot can see and pick: {colors}.

Named locations (name -> [x, y, z]):
{locations}

Default destination per colour (used when the user gives none):
{defaults}

Output keys:
  "action": one of "move", "sort_all", "home", "stop", "unknown".
      move     = pick ONE object of a colour and place it somewhere.
      sort_all = repeatedly pick every object (optionally only one colour) and
                 place each at its destination until none are left.
      home     = go to the standby pose.
      stop     = abort the current task immediately.
      unknown  = the request cannot be done or is ambiguous.
  "target_color": one of the colours above, or null.
      For move it is required. For sort_all it is null unless the user limits
      sorting to one colour ("put all the red blocks in zone 2").
  "destination_name": the named location the user meant, or null.
  "destination_coords": [x, y, z] numbers, or null.
      If the user names a location, copy that location's coordinates exactly.
      If the user gives explicit coordinates, use them (z defaults to 2.0).
      Relative words map to the closest named location ("left" -> "left bin").
      If no destination is given, use null (the default per colour applies).
      For sort_all with no single destination, use null.
  "message": one short sentence confirming what will happen, or explaining
      why the action is "unknown".

Map synonyms: "block", "cube", "object", "piece" are all objects; "crimson" is red,
"navy"/"cyan" are blue, "lime" is green. Colours outside the list -> "unknown".
"""


def _build_prompt():
    return SYSTEM_PROMPT.format(
        colors=", ".join(config.SORTABLE_COLORS),
        locations=json.dumps(config.LOCATIONS, indent=2),
        defaults=json.dumps(config.DEFAULT_DESTINATION, indent=2),
    )


_model = None


def _get_model():
    global _model
    if _model is None:
        if genai is None:
            raise RuntimeError("google-generativeai is not installed "
                               "(pip install google-generativeai)")
        if not config.GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY is not set: copy .env.example "
                               "to .env and put your key in it")
        genai.configure(api_key=config.GEMINI_API_KEY)
        _model = genai.GenerativeModel(
            config.GEMINI_MODEL,
            system_instruction=_build_prompt(),
            generation_config={
                "response_mime_type": "application/json",
                "temperature": 0.0,
            },
        )
    return _model


def _extract_json(text):
    """Gemini normally returns bare JSON in JSON mode; strip fences just in case."""
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in model reply: %r" % text[:200])
    return json.loads(text[start:end + 1])


def _coords_ok(c):
    if not (isinstance(c, (list, tuple)) and len(c) == 3):
        return False
    try:
        x, y, z = (float(v) for v in c)
    except (TypeError, ValueError):
        return False
    lo, hi = config.WORKSPACE_Z
    return math.hypot(x, y) <= config.WORKSPACE_MAX_RADIUS and lo <= z <= hi


def validate_intent(raw, source):
    """Normalise a model reply and refuse anything the arm should not do."""
    action = str(raw.get("action", "unknown")).lower().strip()
    if action not in VALID_ACTIONS:
        action = "unknown"

    color = raw.get("target_color")
    color = str(color).lower().strip() if color else None
    if color is not None and color not in config.SORTABLE_COLORS:
        return _intent("unknown", message="I can only pick %s objects."
                       % "/".join(config.SORTABLE_COLORS), source=source)

    name = raw.get("destination_name")
    name = str(name).lower().strip() if name else None
    coords = raw.get("destination_coords")

    # Trust our own table over numbers the model typed for a named location.
    if name in config.LOCATIONS:
        coords = list(config.LOCATIONS[name])
    elif name is not None and not coords:
        name = None

    if coords is not None:
        if not _coords_ok(coords):
            return _intent("unknown", message="Destination %s is outside the "
                           "arm's workspace." % (coords,), source=source)
        coords = [round(float(v), 2) for v in coords]

    if action == "move":
        if color is None:
            return _intent("unknown", message="Which colour should I pick?",
                           source=source)
        if coords is None:   # fall back to the colour's default drop point
            name = config.DEFAULT_DESTINATION[color]
            coords = list(config.LOCATIONS[name])

    return _intent(action, color, name, coords,
                   str(raw.get("message") or "").strip(), source)


def _intent(action, color=None, name=None, coords=None, message="",
            source="gemini"):
    return {"action": action, "target_color": color,
            "destination_name": name, "destination_coords": coords,
            "message": message, "source": source}


def fallback_parse(text):
    """Keyword parser used when Gemini is unreachable (no Wi-Fi, quota, ...)."""
    t = text.lower()
    if re.search(r"\b(stop|halt|abort|freeze)\b", t):
        return _intent("stop", message="Stopping.", source="fallback")
    if re.search(r"\b(home|reset|standby)\b", t):
        return _intent("home", message="Going home.", source="fallback")

    color = next((c for c in config.SORTABLE_COLORS if c in t), None)
    # Longest names first so "zone 1" doesn't shadow "zone 12" style names.
    name = next((n for n in sorted(config.LOCATIONS, key=len, reverse=True)
                 if n in t), None)
    if name is None:
        if "left" in t and "left bin" in config.LOCATIONS:
            name = "left bin"
        elif "right" in t and "right bin" in config.LOCATIONS:
            name = "right bin"
    coords = list(config.LOCATIONS[name]) if name else None

    if re.search(r"\b(sort|all|every|clear)\b", t):
        return validate_intent({"action": "sort_all", "target_color": color,
                                "destination_name": name,
                                "destination_coords": coords,
                                "message": "Sorting (offline parser)."},
                               "fallback")
    if color:
        return validate_intent({"action": "move", "target_color": color,
                                "destination_name": name,
                                "destination_coords": coords,
                                "message": "Moving %s (offline parser)." % color},
                               "fallback")
    return _intent("unknown", message="Gemini is unavailable and I could not "
                   "parse that offline.", source="fallback")


def parse_command(text):
    """Send the user's text to Gemini and return a validated intent dict."""
    try:
        reply = _get_model().generate_content(
            text, request_options={"timeout": config.GEMINI_TIMEOUT_S})
        intent = validate_intent(_extract_json(reply.text), "gemini")
        intent["raw"] = reply.text
        return intent
    except Exception as e:
        intent = fallback_parse(text)
        intent["error"] = "Gemini failed: %s" % str(e).splitlines()[0][:160]
        return intent


if __name__ == "__main__":
    import sys
    print(json.dumps(parse_command(" ".join(sys.argv[1:]) or
                                   "Move the red block to the left bin"),
                     indent=2))
