"""Test-only deterministic script writer (the application never imports this).

Produces a plausible script from the brief using per-preset vocabulary so the
whole UI and pipeline can be exercised before any LLM is installed.
"""

from __future__ import annotations

import json
import random
import zlib
from typing import Any

from reelforge.llm.splitter import scene_count_for, split_into_scenes, target_words
from reelforge.projects.presets import get_preset
from reelforge.schemas.brief import Brief
from reelforge.util.text import keywords, split_sentences, title_case, truncate

from .vocab import vocab_for

_MOVES = ["zoom_in", "pan_right", "zoom_out", "pan_left", "pan_up", "zoom_in", "pan_down"]


def _topic_phrase(brief: Brief) -> str:
    kws = keywords(brief.idea, limit=3)
    if not kws:
        return "this story"
    if len(kws) >= 2:
        return f"the {kws[0]} {kws[1]}" if len(kws[0]) + len(kws[1]) < 22 else f"the {kws[0]}"
    return f"the {kws[0]}"


def mock_script_dict(brief: Brief) -> dict[str, Any]:
    preset = get_preset(brief.story_type)
    vocab = vocab_for(brief.story_type)
    seed = zlib.crc32(brief.idea.encode("utf-8")) ^ (brief.seed or 0)
    rng = random.Random(seed)
    n = scene_count_for(brief.target_duration_s)
    kw = _topic_phrase(brief)
    style = brief.visual_style or preset["defaults"].get("visual_style", "")

    if brief.input_mode == "full_script":
        narrations = split_into_scenes(brief.idea, n)
    else:
        narrations = [rng.choice(vocab["hooks"]).format(kw=kw)]
        idea_sents = split_sentences(brief.idea)
        if idea_sents and len(idea_sents[0].split()) <= 28:
            narrations.append(idea_sents[0].rstrip(".!?") + ".")
        beats = list(vocab["beats"])
        rng.shuffle(beats)
        while len(narrations) < n - 1:
            narrations.append(beats[(len(narrations)) % len(beats)].format(kw=kw))
        narrations.append(rng.choice(vocab["endings"]).format(kw=kw))
        narrations = narrations[:n]
        # pad middle scenes with extra beats until the narration roughly fits the target duration
        want = target_words(brief.target_duration_s) * 0.92
        extra = [b.format(kw=kw) for b in beats]
        k = 0
        while sum(len(x.split()) for x in narrations) < want and len(narrations) > 2 and k < 3 * n:
            idx = 1 + (k % (len(narrations) - 2))
            narrations[idx] = narrations[idx] + " " + extra[(k + 3) % len(extra)]
            k += 1
        narrations = [s[:1].upper() + s[1:] for s in narrations]

    bible = f"Main subject: {kw}. Recurring setting: {vocab['subjects'][0]}."
    scenes = []
    count = len(narrations)
    for i, text in enumerate(narrations, start=1):
        subject = vocab["subjects"][(i - 1) % len(vocab["subjects"])]
        light = vocab["lighting"][(i - 1) % len(vocab["lighting"])]
        ai = brief.motion_mode == "ai_all" or (brief.motion_mode == "ai_selected" and i in (1, (count + 1) // 2))
        scenes.append({
            "narration": text,
            "image_prompt": f"{subject}, related to {kw}, {light}, vertical composition, {style}".strip(", "),
            "motion_prompt": rng.choice(["slow push-in, subtle atmospheric movement",
                                         "gentle parallax, drifting particles", "soft light flicker, slow pan",
                                         "mist drifting, slight camera sway"]),
            "camera_move": _MOVES[(i - 1) % len(_MOVES)],
            "on_screen_text": "",
            "use_ai_motion": ai,
        })
    title = title_case(truncate(brief.title or kw, 70))
    hashtags = list(preset["hashtags"]) + [f"#{k}" for k in keywords(brief.idea, limit=3)]
    return {
        "title": title,
        "hook": narrations[0] if narrations else "",
        "visual_bible": bible,
        "scenes": scenes,
        "publish": {
            "title": title,
            "description": truncate(f"{narrations[0]} {brief.idea}", 220) if narrations else brief.idea[:200],
            "hashtags": hashtags[:8],
            "thumbnail_text": truncate(" ".join(title.split()[:5]), 40),
        },
    }


def mock_script_json(brief: Brief) -> str:
    return json.dumps(mock_script_dict(brief), ensure_ascii=False, indent=1)
