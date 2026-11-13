"""Turn raw LLM output into a validated :class:`Script`.

Small local models make predictable mistakes (markdown fences, <think> blocks,
trailing commas, alternative key names, odd camera-move spellings). We fix what
can be fixed deterministically and report the rest as errors for a repair round.
"""

from __future__ import annotations

import difflib
import json
import re
from typing import Any

from pydantic import ValidationError

from ..schemas.common import CAMERA_MOVES
from ..schemas.script import Script, scene_id
from ..util.text import normalize_ws, word_count

SCRIPT_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "hook": {"type": "string"},
        "visual_bible": {"type": "string"},
        "scenes": {
            "type": "array",
            "minItems": 2,
            "maxItems": 24,
            "items": {
                "type": "object",
                "properties": {
                    "narration": {"type": "string"},
                    "image_prompt": {"type": "string"},
                    "motion_prompt": {"type": "string"},
                    "camera_move": {"type": "string", "enum": list(CAMERA_MOVES)},
                    "on_screen_text": {"type": "string"},
                },
                "required": ["narration", "image_prompt", "motion_prompt", "camera_move"],
            },
        },
        "publish": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "description": {"type": "string"},
                "hashtags": {"type": "array", "items": {"type": "string"}},
                "thumbnail_text": {"type": "string"},
            },
            "required": ["title", "description", "hashtags"],
        },
    },
    "required": ["title", "scenes", "publish"],
}

_THINK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.S | re.I)

_MOVE_ALIASES = {
    "push_in": "zoom_in", "push-in": "zoom_in", "dolly_in": "zoom_in", "zoom": "zoom_in", "zoomin": "zoom_in",
    "pull_out": "zoom_out", "pull-out": "zoom_out", "dolly_out": "zoom_out", "zoomout": "zoom_out",
    "pan": "pan_right", "pan_l": "pan_left", "pan_r": "pan_right", "truck_left": "pan_left",
    "truck_right": "pan_right", "tilt_up": "pan_up", "tilt_down": "pan_down", "still": "static", "none": "static",
    "fixed": "static",
}


def strip_think(text: str) -> str:
    text = _THINK_RE.sub("", text or "")
    # an unterminated <think> (model cut off) - drop everything before the first '{' after it
    if "<think>" in text.lower():
        idx = text.lower().index("<think>")
        brace = text.find("{", idx)
        text = text[:idx] + (text[brace:] if brace >= 0 else "")
    return text.strip()


def extract_json_text(text: str) -> str | None:
    """Return the first balanced top-level JSON object in ``text``."""
    text = strip_think(text)
    m = _FENCE_RE.search(text)
    if m and "{" in m.group(1):
        text = m.group(1)
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return text[start:]  # unbalanced (truncated output) - let the parser report it


def loads_lenient(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    fixed = re.sub(r",\s*([}\]])", r"\1", text)          # trailing commas
    fixed = fixed.replace("“", '"').replace("”", '"')      # smart quotes used as delimiters
    fixed = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", fixed)
    return json.loads(fixed)


def _pick(d: dict[str, Any], *names: str, default: Any = "") -> Any:
    for n in names:
        if n in d and d[n] not in (None, ""):
            return d[n]
    return default


def normalize_move(value: Any) -> str:
    v = str(value or "").strip().lower().replace(" ", "_")
    if v in CAMERA_MOVES:
        return v
    if v in _MOVE_ALIASES:
        return _MOVE_ALIASES[v]
    for move in CAMERA_MOVES:
        if move.replace("_", "") in v.replace("_", ""):
            return move
    return "zoom_in"


def normalize_script_dict(data: dict[str, Any], *, language: str = "en") -> dict[str, Any]:
    raw_scenes = _pick(data, "scenes", "scene_plan", "shots", default=[])
    if isinstance(raw_scenes, dict):
        raw_scenes = list(raw_scenes.values())
    scenes = []
    for i, s in enumerate(raw_scenes if isinstance(raw_scenes, list) else [], start=1):
        if isinstance(s, str):
            s = {"narration": s}
        if not isinstance(s, dict):
            continue
        narration = normalize_ws(str(_pick(s, "narration", "voiceover", "text", "line", "script", "dialogue")))
        image_prompt = normalize_ws(str(_pick(s, "image_prompt", "image", "visual", "prompt", "visual_prompt",
                                              "image_description")))
        scenes.append({
            "id": scene_id(i),
            "narration": narration,
            "image_prompt": image_prompt or narration,
            "motion_prompt": normalize_ws(str(_pick(s, "motion_prompt", "motion", "animation"))),
            "camera_move": normalize_move(_pick(s, "camera_move", "camera", "move")),
            "on_screen_text": normalize_ws(str(_pick(s, "on_screen_text", "overlay_text")))[:120] or None,
            "use_ai_motion": bool(s.get("use_ai_motion", False)),
        })
    publish = data.get("publish") if isinstance(data.get("publish"), dict) else {}
    title = normalize_ws(str(_pick(data, "title", default=publish.get("title", ""))))
    return {
        "title": title[:160],
        "hook": normalize_ws(str(_pick(data, "hook", default=scenes[0]["narration"] if scenes else "")))[:400],
        "language": language,
        "visual_bible": normalize_ws(str(_pick(data, "visual_bible", "style_bible", "characters")))[:1500],
        "scenes": scenes,
        "publish": {
            "title": normalize_ws(str(publish.get("title") or title))[:160],
            "description": normalize_ws(str(publish.get("description", "")))[:3000],
            "hashtags": publish.get("hashtags") or data.get("hashtags") or [],
            "thumbnail_text": normalize_ws(str(publish.get("thumbnail_text", "")))[:80],
        },
    }


def narration_similarity(a: str, b: str) -> float:
    wa = re.findall(r"\w+", a.lower())
    wb = re.findall(r"\w+", b.lower())
    if not wa or not wb:
        return 0.0
    return difflib.SequenceMatcher(None, wa, wb, autojunk=False).ratio()


def parse_script(raw: str, *, language: str = "en", expected_scenes: int | None = None,
                 original_script: str | None = None) -> tuple[Script | None, list[str]]:
    """Parse raw model output. Returns (script, errors). ``errors`` is empty on success."""
    text = extract_json_text(raw or "")
    if not text:
        return None, ["The answer did not contain a JSON object."]
    try:
        data = loads_lenient(text)
    except json.JSONDecodeError as exc:
        return None, [f"Invalid JSON ({exc.msg} at character {exc.pos}). The output may have been cut off."]
    if not isinstance(data, dict):
        return None, ["The JSON must be an object with 'title', 'scenes' and 'publish'."]
    norm = normalize_script_dict(data, language=language)
    errors: list[str] = []
    if len(norm["scenes"]) < 2:
        errors.append("'scenes' must contain at least 2 scenes, each with 'narration' and 'image_prompt'.")
    empty = [s["id"] for s in norm["scenes"] if not s["narration"]]
    if empty:
        errors.append(f"Scenes {', '.join(empty)} have empty narration.")
    if expected_scenes and norm["scenes"] and abs(len(norm["scenes"]) - expected_scenes) > max(2, expected_scenes // 2):
        errors.append(f"Use about {expected_scenes} scenes (got {len(norm['scenes'])}).")
    if original_script and norm["scenes"]:
        joined = " ".join(s["narration"] for s in norm["scenes"])
        if narration_similarity(joined, original_script) < 0.85:
            errors.append("The narration must keep the original script text word for word; only split it into scenes.")
    if errors:
        return None, errors
    try:
        script = Script.model_validate(norm)
    except ValidationError as exc:
        msgs = []
        for e in exc.errors(include_url=False)[:6]:
            loc = ".".join(str(x) for x in e.get("loc", []))
            msgs.append(f"{loc}: {e.get('msg')}")
        return None, msgs
    return script, []


def narration_word_stats(script: Script, duration_s: float) -> dict[str, float]:
    words = sum(word_count(s.narration) for s in script.scenes)
    return {"words": words, "target_words": duration_s * 2.4, "est_seconds": words / 2.4}
