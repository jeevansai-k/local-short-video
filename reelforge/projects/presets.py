"""Story-type presets used when creating a project folder.

Each preset provides brief defaults, extra script-writing guidance for the LLM,
and hashtags.
"""

from __future__ import annotations

from typing import Any

PRESETS: dict[str, dict[str, Any]] = {
    "horror": {
        "name": "Horror Stories",
        "description": "Short eerie tales with a twist ending.",
        "defaults": {
            "story_type": "horror",
            "tone": "eerie, suspenseful, slow-burning dread",
            "target_duration_s": 45,
            "visual_style": "cinematic dark horror film still, moody low-key lighting, film grain, desaturated teal shadows",
            "motion_mode": "kenburns",
            "voice": {"voice_id": "am_michael", "speed": 0.95},
            "captions": {"style": "horror", "highlight_words": True, "uppercase": False},
            "music": {"enabled": True, "track": "builtin:dark_drone", "volume_db": -22},
            "quality_profile": "safe",
        },
        "guidance": "Open with an unsettling hook. Build tension scene by scene. End with a chilling twist or an open question. Never show gore.",
        "hashtags": ["#horror", "#scarystories", "#creepy", "#horrorstory", "#shorts"],
    },
    "motivation": {
        "name": "Motivation Stories",
        "description": "Uplifting short stories with a clear lesson.",
        "defaults": {
            "story_type": "motivation",
            "tone": "warm, uplifting, determined",
            "target_duration_s": 40,
            "visual_style": "cinematic golden hour photography, warm light, shallow depth of field, inspiring",
            "motion_mode": "kenburns",
            "voice": {"voice_id": "af_heart", "speed": 1.0},
            "captions": {"style": "bold_pop", "highlight_words": True, "uppercase": True},
            "music": {"enabled": True, "track": "builtin:uplift", "volume_db": -20},
            "quality_profile": "safe",
        },
        "guidance": "Start with a relatable struggle, show the turning point, end with an actionable lesson in one line.",
        "hashtags": ["#motivation", "#inspiration", "#mindset", "#success", "#shorts"],
    },
    "history": {
        "name": "History Stories",
        "description": "Fascinating moments from history, told dramatically.",
        "defaults": {
            "story_type": "history",
            "tone": "dramatic, curious, documentary",
            "target_duration_s": 50,
            "visual_style": "historical oil painting style, dramatic chiaroscuro lighting, rich textures, museum quality",
            "motion_mode": "kenburns",
            "voice": {"voice_id": "bm_george", "speed": 1.0},
            "captions": {"style": "clean", "highlight_words": True, "uppercase": False},
            "music": {"enabled": True, "track": "builtin:ambient_pad", "volume_db": -21},
            "quality_profile": "safe",
        },
        "guidance": "Be factually careful: avoid invented dates or names; prefer well-known facts. Hook with the most surprising detail.",
        "hashtags": ["#history", "#historyfacts", "#didyouknow", "#storytime", "#shorts"],
    },
    "ai_facts": {
        "name": "AI Facts",
        "description": "Quick, clear facts about artificial intelligence and technology.",
        "defaults": {
            "story_type": "ai_facts",
            "tone": "clear, energetic, curious",
            "target_duration_s": 35,
            "visual_style": "clean futuristic 3D render, neon accents, soft studio lighting, high detail",
            "motion_mode": "kenburns",
            "voice": {"voice_id": "af_sarah", "speed": 1.05},
            "captions": {"style": "bold_pop", "highlight_words": True, "uppercase": True},
            "music": {"enabled": True, "track": "builtin:uplift", "volume_db": -22},
            "quality_profile": "safe",
        },
        "guidance": "One idea per scene. Use simple words and concrete examples. Avoid hype and unverifiable claims.",
        "hashtags": ["#ai", "#artificialintelligence", "#tech", "#facts", "#shorts"],
    },
    "custom": {
        "name": "Custom",
        "description": "Start from neutral defaults.",
        "defaults": {
            "story_type": "custom",
            "tone": "engaging, clear",
            "target_duration_s": 45,
            "visual_style": "cinematic photography, natural light, high detail",
            "motion_mode": "kenburns",
            "voice": {"voice_id": "", "speed": 1.0},
            "captions": {"style": "bold_pop", "highlight_words": True, "uppercase": False},
            "music": {"enabled": False, "track": "builtin:ambient_pad", "volume_db": -20},
            "quality_profile": "safe",
        },
        "guidance": "Hook the viewer in the first sentence and keep every scene visual.",
        "hashtags": ["#story", "#shorts", "#reels"],
    },
}


def get_preset(name: str) -> dict[str, Any]:
    return PRESETS.get(name) or PRESETS["custom"]


def preset_summaries() -> list[dict[str, Any]]:
    return [
        {"id": k, "name": v["name"], "description": v["description"], "defaults": v["defaults"]}
        for k, v in PRESETS.items()
    ]
