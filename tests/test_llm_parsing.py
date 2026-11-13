from __future__ import annotations

import json

from reelforge.llm.mock_writer import mock_script_dict
from reelforge.llm.parsing import extract_json_text, normalize_move, parse_script, strip_think
from reelforge.llm.prompts import render
from reelforge.llm.splitter import scene_count_for, split_into_scenes
from reelforge.schemas.brief import Brief

GOOD = {
    "title": "The Last Train",
    "hook": "I fell asleep.",
    "scenes": [
        {"narration": "I fell asleep on the train.", "image_prompt": "empty subway car", "motion_prompt": "sway",
         "camera_move": "zoom_in"},
        {"narration": "Nobody was there.", "image_prompt": "dark platform", "motion_prompt": "", "camera_move": "Pan Left"},
        {"narration": "Then it stopped.", "image_prompt": "doors", "motion_prompt": "", "camera_move": "push-in"},
    ],
    "publish": {"title": "T", "description": "D", "hashtags": ["horror", "#scary story"]},
}


def test_parse_clean_json() -> None:
    script, errors = parse_script(json.dumps(GOOD), expected_scenes=3)
    assert errors == []
    assert [s.id for s in script.scenes] == ["s01", "s02", "s03"]
    assert [s.camera_move for s in script.scenes] == ["zoom_in", "pan_left", "zoom_in"]
    assert script.publish.hashtags == ["#horror", "#scarystory"]


def test_parse_with_think_fences_and_trailing_commas() -> None:
    raw = "<think>planning...</think>\nHere you go:\n```json\n" + json.dumps(GOOD)[:-1] + ",}\n```"
    script, errors = parse_script(raw)
    assert errors == [] and script.title == "The Last Train"


def test_parse_alias_keys() -> None:
    data = {"title": "x", "scenes": [{"text": "Line one.", "visual": "a cat"}, {"voiceover": "Line two.", "prompt": "a dog"}],
            "publish": {"title": "x", "description": "", "hashtags": []}}
    script, errors = parse_script(json.dumps(data))
    assert not errors
    assert script.scenes[0].narration == "Line one." and script.scenes[1].image_prompt == "a dog"


def test_parse_errors_reported() -> None:
    _, errors = parse_script("no json here")
    assert errors
    _, errors = parse_script('{"title": "x", "scenes": [{"narration": "only one"}]}')
    assert any("at least 2" in e for e in errors)
    _, errors = parse_script('{"title": "x", "scenes": [')
    assert errors


def test_full_script_must_keep_words() -> None:
    original = "One two three four. Five six seven eight. Nine ten eleven twelve."
    changed = {"title": "x", "scenes": [{"narration": "Completely different words here.", "image_prompt": "a"},
                                       {"narration": "Nothing alike at all.", "image_prompt": "b"}]}
    _, errors = parse_script(json.dumps(changed), original_script=original)
    assert any("word for word" in e for e in errors)


def test_strip_unterminated_think() -> None:
    assert strip_think('<think>long reasoning {"a": 1}').startswith("{")
    assert extract_json_text('noise {"a": {"b": "}"}} tail') == '{"a": {"b": "}"}}'


def test_normalize_move() -> None:
    assert normalize_move("tilt up") == "pan_up"
    assert normalize_move("STATIC") == "static"
    assert normalize_move("weird") == "zoom_in"


def test_render_placeholders_keep_json_braces() -> None:
    out = render('{"a": "{{x}}", "b": {{ y }}, "c": "{{missing}}"}', {"x": "hi", "y": 3})
    assert out == '{"a": "hi", "b": 3, "c": ""}'


def test_splitter_balances_scenes() -> None:
    text = " ".join(f"Sentence number {i} has some words." for i in range(1, 13))
    scenes = split_into_scenes(text, 4)
    assert len(scenes) == 4
    assert " ".join(scenes).split() == text.split()
    assert scene_count_for(45) == 9 and scene_count_for(5) == 3 and scene_count_for(500) == 16


def test_mock_writer_deterministic_and_valid() -> None:
    b = Brief(idea="A lighthouse keeper hears knocking inside the walls.", story_type="horror", target_duration_s=45)
    a1, a2 = mock_script_dict(b), mock_script_dict(b)
    assert a1 == a2
    script, errors = parse_script(json.dumps(a1))
    assert errors == []
    words = sum(len(s.narration.split()) for s in script.scenes)
    assert 0.6 * 45 * 2.4 < words < 1.6 * 45 * 2.4
    fs = Brief(idea="First line here. Second line there. Third one too. Fourth ends it.", input_mode="full_script",
               target_duration_s=20)
    d = mock_script_dict(fs)
    assert " ".join(s["narration"] for s in d["scenes"]).split() == fs.idea.split()
