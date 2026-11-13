"""Story-type presets used when creating a project folder.

Each preset provides brief defaults, extra script-writing guidance for the LLM,
and vocabulary for the deterministic mock script writer.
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
        "mock": {
            "hooks": ["Nobody believed {kw} could be real.", "They told me never to go near {kw} after dark.",
                      "Every night at 3 AM, {kw} begins again."],
            "beats": ["The first sign was small: {kw} moved when no one was watching.",
                      "I found a note that read: do not trust the silence.",
                      "The lights flickered, and the air turned cold around {kw}.",
                      "Footsteps followed me, matching every step I took.",
                      "The old photographs showed the same shadow, year after year.",
                      "Something behind the door whispered my name.",
                      "I ran, but the hallway kept getting longer.",
                      "Then the phone rang. It was my own number."],
            "endings": ["And {kw} is still waiting for the next visitor.", "I never went back. But something came with me."],
            "subjects": ["an abandoned house", "a foggy forest path", "a flickering hallway", "an old rotary phone",
                         "a dusty attic window", "a lone figure in the mist"],
            "lighting": ["cold moonlight", "a single flickering bulb", "dim candlelight", "pale fog glow"],
            "palette": [(14, 18, 28), (70, 22, 30)],
        },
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
        "mock": {
            "hooks": ["Everyone said {kw} was impossible.", "This is what {kw} taught me about never quitting.",
                      "One small decision about {kw} changed everything."],
            "beats": ["At first, every attempt at {kw} failed.", "The doubts were louder than the dreams.",
                      "But every morning, the work continued, one step at a time.",
                      "Progress was invisible, until suddenly it was not.",
                      "The turning point came from a single lesson about {kw}.",
                      "Discipline beat motivation on the hardest days.",
                      "Small wins stacked into something big."],
            "endings": ["Start today. Your future self is watching.", "The secret was never talent. It was showing up."],
            "subjects": ["a runner at sunrise", "a climber on a mountain ridge", "a quiet desk with an open notebook",
                         "a city skyline at dawn", "hands planting a small tree"],
            "lighting": ["golden hour sunlight", "soft morning light", "warm backlight", "bright clear sky"],
            "palette": [(255, 170, 60), (90, 40, 120)],
        },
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
        "mock": {
            "hooks": ["In the history of {kw}, one moment changed everything.", "Few people know the real story of {kw}.",
                      "This forgotten chapter of {kw} sounds like fiction."],
            "beats": ["It began in a time of uncertainty and change.", "Leaders argued while ordinary people waited.",
                      "A single decision about {kw} set events in motion.",
                      "Messengers carried news across great distances.",
                      "What followed surprised even the people who were there.",
                      "Historians still debate what really happened."],
            "endings": ["And that is how {kw} shaped the world we know.", "History rarely repeats, but it often rhymes."],
            "subjects": ["an ancient city at dusk", "a candlelit council chamber", "a ship on stormy seas",
                         "a messenger on horseback", "an old map on a wooden table"],
            "lighting": ["dramatic candlelight", "stormy daylight", "warm lantern glow", "low sunset light"],
            "palette": [(120, 80, 40), (30, 30, 50)],
        },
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
        "mock": {
            "hooks": ["Here is something about {kw} most people get wrong.", "{kw} explained in under a minute.",
                      "Three facts about {kw} that sound made up."],
            "beats": ["First, {kw} does not think the way humans do.", "It learns patterns from huge amounts of examples.",
                      "Training can take weeks on thousands of chips.", "But running a small model can fit on a laptop.",
                      "The tricky part is knowing when it is wrong.", "That is why people still check the results."],
            "endings": ["Follow for more facts about {kw}.", "Now you know more about {kw} than most people."],
            "subjects": ["a glowing neural network", "a laptop with code on screen", "a robot hand touching a human hand",
                         "a futuristic server room", "floating holographic charts"],
            "lighting": ["neon blue light", "soft studio light", "purple rim light", "bright clean light"],
            "palette": [(20, 30, 70), (0, 180, 200)],
        },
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
        "mock": {
            "hooks": ["This is the story of {kw}.", "You will not believe what happened with {kw}."],
            "beats": ["It started on an ordinary day.", "Then something unexpected happened with {kw}.",
                      "Nobody was ready for what came next.", "Step by step, the truth came out.",
                      "And the ending changed everything."],
            "endings": ["That is the story of {kw}.", "Would you have done the same?"],
            "subjects": ["a city street", "a quiet room", "an open landscape", "a close-up portrait"],
            "lighting": ["natural daylight", "soft window light", "evening light"],
            "palette": [(40, 60, 90), (200, 120, 80)],
        },
    },
}


def get_preset(name: str) -> dict[str, Any]:
    return PRESETS.get(name) or PRESETS["custom"]


def preset_summaries() -> list[dict[str, Any]]:
    return [
        {"id": k, "name": v["name"], "description": v["description"], "defaults": v["defaults"]}
        for k, v in PRESETS.items()
    ]
