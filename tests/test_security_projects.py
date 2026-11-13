from __future__ import annotations

from pathlib import Path

import pytest

from reelforge.errors import Conflict, PathSecurityError, ValidationFailed
from reelforge.schemas.brief import Brief, brief_with_defaults
from reelforge.security import (
    check_engine_url,
    is_loopback_host,
    safe_join,
    sanitize_filename,
    slugify,
    validate_relpath,
    validate_slug,
)
from reelforge.util.atomic import atomic_write_json, read_json


@pytest.mark.parametrize("bad", ["../x", "a/../../b", "/etc/passwd", "C:\\Windows", "C:/x", "a\x00b", "con.txt",
                                 "folder/aux/x", "trailing. ", "", "\\\\server\\share"])
def test_relpath_rejects_traversal_and_reserved(bad: str) -> None:
    with pytest.raises(PathSecurityError):
        validate_relpath(bad)


def test_safe_join_stays_inside(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    assert safe_join(tmp_path, "a/b.txt") == (tmp_path / "a" / "b.txt").resolve()
    with pytest.raises(PathSecurityError):
        safe_join(tmp_path, "../outside.txt")


def test_safe_join_blocks_symlink_escape(tmp_path: Path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}_outside"
    outside.mkdir()
    link = tmp_path / "link"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks not permitted")
    with pytest.raises(PathSecurityError):
        safe_join(tmp_path, "link/secret.txt")


def test_slugs() -> None:
    assert slugify("Horror Stories!") == "horror_stories"
    assert slugify("CON") == "con_project"
    assert slugify("   ") == "project"
    assert validate_slug("ai_facts") == "ai_facts"
    for bad in ("Ai", "-x", "a b", "x" * 60, "nul"):
        with pytest.raises(PathSecurityError):
            validate_slug(bad)


def test_sanitize_filename() -> None:
    assert sanitize_filename("../../evil.mp3") == "evil.mp3"
    assert sanitize_filename("my song (final).mp3") == "my song _final_.mp3"
    assert sanitize_filename("con.mp3").startswith("file_")


def test_engine_url_must_be_local() -> None:
    assert check_engine_url("http://127.0.0.1:11434/") == "http://127.0.0.1:11434"
    assert check_engine_url("http://localhost:8188") == "http://localhost:8188"
    assert check_engine_url("http://192.168.1.20:8188") == "http://192.168.1.20:8188"
    with pytest.raises(ValidationFailed):
        check_engine_url("http://example.com:11434")
    assert check_engine_url("http://example.com:11434", allow_remote=True)
    with pytest.raises(ValidationFailed):
        check_engine_url("ftp://127.0.0.1")
    assert is_loopback_host("::1") and is_loopback_host("localhost") and not is_loopback_host("10.0.0.1")


def test_atomic_json_roundtrip(tmp_path: Path) -> None:
    f = tmp_path / "x" / "y.json"
    atomic_write_json(f, {"a": 1, "text": "äöü"})
    assert read_json(f) == {"a": 1, "text": "äöü"}
    assert read_json(tmp_path / "missing.json", {"d": 1}) == {"d": 1}
    f.write_text("{broken", encoding="utf-8")
    assert read_json(f, "fallback") == "fallback"


def test_project_creation_layout(projects) -> None:
    cfg = projects.create("Horror Stories", "horror")
    d = projects.project_dir(cfg.slug)
    for sub in ("prompts", "stories", "assets/music", "assets/fonts", "models/workflows", "output"):
        assert (d / sub).is_dir(), sub
    assert (d / "config.json").is_file()
    assert (d / "prompts" / "script_system.md").read_text(encoding="utf-8").strip()
    assert "horror" in (d / "prompts" / "image_style.txt").read_text(encoding="utf-8")
    assert cfg.defaults["story_type"] == "horror"
    with pytest.raises(Conflict):
        projects.create("Horror Stories", "horror")
    assert [p["slug"] for p in projects.list()] == ["horror_stories"]


def test_story_numbering_and_state(projects) -> None:
    cfg = projects.create("AI Facts", "ai_facts")
    store = projects.stories(cfg.slug)
    b = brief_with_defaults({"idea": "How transformers learn"}, cfg.defaults)
    assert b.story_type == "ai_facts" and b.captions.uppercase is True
    ids = [store.create(b) for _ in range(3)]
    assert ids == ["story_001", "story_002", "story_003"]
    st = store.update_state("story_002", lambda s: s.stage("voiceover").warnings.append("hello"))
    assert store.read_state("story_002").stages["voiceover"].warnings == ["hello"]
    assert st.story_id == "story_002"
    assert store.summary("story_001")["status"] == "draft"


def test_brief_defaults_merge_nested() -> None:
    b = brief_with_defaults({"idea": "x idea", "music": {"enabled": True}},
                            {"music": {"enabled": False, "track": "builtin:uplift", "volume_db": -18}, "tone": "calm"})
    assert b.music.enabled is True and b.music.track == "builtin:uplift" and b.music.volume_db == -18
    assert b.tone == "calm"
    with pytest.raises(ValueError):
        Brief(idea="  ")


def test_assets_and_prompts(projects) -> None:
    cfg = projects.create("Motivation", "motivation")
    a = projects.save_asset(cfg.slug, "music", "../My Song.mp3", b"ID3fake")
    assert a["name"] == "My Song.mp3"
    assert projects.list_assets(cfg.slug, "music")[0]["name"] == "My Song.mp3"
    with pytest.raises(ValidationFailed):
        projects.save_asset(cfg.slug, "music", "evil.exe", b"MZ")
    projects.write_prompt(cfg.slug, "negative.txt", "blurry")
    assert projects.read_prompt(cfg.slug, "negative.txt") == "blurry"
    projects.reset_prompt(cfg.slug, "negative.txt")
    assert "watermark" in projects.read_prompt(cfg.slug, "negative.txt")
