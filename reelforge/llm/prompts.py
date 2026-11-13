"""Default prompt templates. Each project gets a copy in its prompts/ folder so
the user can tune them per story type. Placeholders use ``{{name}}``."""

from __future__ import annotations

import re
from typing import Any

SCRIPT_SYSTEM = """You are a professional short-form video scriptwriter for Instagram Reels, YouTube Shorts and TikTok.
You write vertical-video stories that hook viewers in the first second and keep them watching.

Rules:
- Write the narration in {{language_name}}.
- Narration pace is about {{words_per_second}} words per second, so the whole narration should be about {{target_words}} words for {{duration}} seconds.
- Split the story into {{scene_count}} scenes. Each scene has 1-2 short spoken sentences.
- Scene 1 is the hook: put the most intriguing line first.
- Every scene needs a vivid, self-contained "image_prompt" (in English) describing ONE still image: subject, action, setting, lighting, camera angle and mood. Never ask for text, letters, captions, logos or watermarks inside images.
- Keep characters and places visually consistent: write a short "visual_bible" (main character and setting descriptions) and reuse those descriptions in every image_prompt.
- "motion_prompt": one short English sentence describing subtle motion for an image-to-video model (for example "slow push-in, fog drifting, candle flame flickering").
- "camera_move" must be one of: zoom_in, zoom_out, pan_left, pan_right, pan_up, pan_down, static.
- "publish": a catchy title (max 70 characters), a 1-2 sentence description, 5-8 relevant hashtags and "thumbnail_text" (max 5 words).
- Output ONLY valid JSON that matches the requested shape. No markdown fences, no comments, no extra keys.
{{guidance}}"""

SCRIPT_USER = """Story type: {{story_type}}
Tone: {{tone}}
Visual style for images: {{visual_style}}
Target duration: {{duration}} seconds ({{scene_count}} scenes, about {{target_words}} words of narration)

{{input_instructions}}
\"\"\"
{{idea}}
\"\"\"

Return JSON with exactly this shape:
{"title": "...", "hook": "...", "visual_bible": "...", "scenes": [{"narration": "...", "image_prompt": "...", "motion_prompt": "...", "camera_move": "zoom_in", "on_screen_text": ""}], "publish": {"title": "...", "description": "...", "hashtags": ["#example"], "thumbnail_text": "..."}}"""

REPAIR = """Your previous answer could not be used because:
{{errors}}

Return the corrected, complete JSON only (same shape as requested before)."""

INPUT_INSTRUCTIONS = {
    "idea": "Write an original story based on this idea:",
    "topic": "Write an engaging, accurate short story or explainer about this topic:",
    "full_script": (
        "Split the following finished script into scenes. Keep the narration EXACTLY as written "
        "(same words, same order); only decide the scene boundaries and write the image/motion prompts:"
    ),
}

DEFAULT_NEGATIVE = (
    "text, letters, words, caption, watermark, logo, signature, blurry, lowres, deformed, disfigured, "
    "extra fingers, bad anatomy, jpeg artifacts, duplicate, cropped"
)
DEFAULT_MOTION_STYLE = "subtle cinematic motion, stable camera, natural movement"

PROMPT_FILES: dict[str, str] = {
    "script_system.md": SCRIPT_SYSTEM,
    "script_user.md": SCRIPT_USER,
    "repair.md": REPAIR,
    "image_style.txt": "",
    "negative.txt": DEFAULT_NEGATIVE,
    "motion_style.txt": DEFAULT_MOTION_STYLE,
}

_PLACEHOLDER = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")


def render(template: str, values: dict[str, Any]) -> str:
    """Replace ``{{name}}`` placeholders. Unknown names become empty strings.
    (No logic, so prompts may safely contain JSON braces.)"""
    return _PLACEHOLDER.sub(lambda m: str(values.get(m.group(1), "")), template)
