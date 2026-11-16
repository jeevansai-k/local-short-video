"""Project (story-type folder) management."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from ..errors import Conflict, NotFound, ReelForgeError, ValidationFailed
from ..llm.prompts import PROMPT_FILES
from ..schemas.project import ProjectConfig
from ..security import safe_join, sanitize_filename, slugify, validate_slug
from ..util.atomic import atomic_write_json, atomic_write_text, read_json
from ..util.timefmt import now_iso
from .presets import get_preset
from .stories import StoryStore

PROJECT_SUBDIRS = (
    "prompts", "prompts/brief_templates", "stories", "assets/music", "assets/fonts",
    "models/workflows", "models/voices", "models/loras", "output",
)

ASSET_KINDS: dict[str, dict[str, Any]] = {
    "music": {"dir": "assets/music", "ext": {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac"}, "max_mb": 60},
    "fonts": {"dir": "assets/fonts", "ext": {".ttf", ".otf"}, "max_mb": 25},
    "logo": {"dir": "assets", "ext": {".png", ".jpg", ".jpeg", ".webp"}, "max_mb": 10},
    "workflows": {"dir": "models/workflows", "ext": {".json"}, "max_mb": 5},
}

OUTPUT_EXT = {".mp4", ".srt", ".vtt", ".jpg", ".png", ".txt", ".json", ".ass"}


class ProjectManager:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------- basics
    def project_dir(self, slug: str, *, must_exist: bool = True) -> Path:
        validate_slug(slug, "project name")
        d = safe_join(self.root, slug)
        if must_exist and not (d / "config.json").is_file():
            raise NotFound(f"Project '{slug}' does not exist.")
        return d

    def exists(self, slug: str) -> bool:
        try:
            self.project_dir(slug)
            return True
        except Exception:
            return False

    def slugs(self) -> list[str]:
        out = []
        for d in sorted(self.root.iterdir()) if self.root.is_dir() else []:
            if d.is_dir() and (d / "config.json").is_file():
                try:
                    validate_slug(d.name)
                except Exception:
                    continue
                out.append(d.name)
        return out

    def get_config(self, slug: str) -> ProjectConfig:
        d = self.project_dir(slug)
        data = read_json(d / "config.json")
        if data is None:
            raise NotFound(f"Project '{slug}' has no readable config.json.")
        data.setdefault("slug", slug)
        data.setdefault("name", slug)
        return ProjectConfig.model_validate(data)

    def save_config(self, slug: str, cfg: ProjectConfig) -> ProjectConfig:
        d = self.project_dir(slug)
        cfg = cfg.model_copy(update={"slug": slug, "updated_at": now_iso()})
        atomic_write_json(d / "config.json", cfg)
        return cfg

    def stories(self, slug: str) -> StoryStore:
        return StoryStore(self.project_dir(slug), slug)

    # ------------------------------------------------------------- create
    def create(self, name: str, preset: str = "custom", slug: str | None = None,
               description: str = "") -> ProjectConfig:
        name = (name or "").strip()
        if not name:
            raise ValidationFailed("Project name is required.")
        slug = validate_slug(slug) if slug else slugify(name)
        d = self.project_dir(slug, must_exist=False)
        if (d / "config.json").exists():
            raise Conflict(f"A project folder named '{slug}' already exists.")
        p = get_preset(preset)
        for sub in PROJECT_SUBDIRS:
            (d / sub).mkdir(parents=True, exist_ok=True)
        now = now_iso()
        cfg = ProjectConfig(
            name=name[:80], slug=slug, preset=preset if preset in _preset_ids() else "custom",
            description=description or p["description"], defaults=dict(p["defaults"]),
            created_at=now, updated_at=now,
        )
        atomic_write_json(d / "config.json", cfg)
        for fname, content in PROMPT_FILES.items():
            target = d / "prompts" / fname
            if not target.exists():
                if fname == "image_style.txt":
                    content = p["defaults"].get("visual_style", "")
                if fname == "script_system.md" and p.get("guidance"):
                    content = content.replace("{{guidance}}", "{{guidance}}\n- Story-type guidance: " + p["guidance"])
                atomic_write_text(target, content)
        readme = d / "README.md"
        if not readme.exists():
            atomic_write_text(readme, _PROJECT_README.format(name=name, slug=slug))
        return cfg

    def summary(self, slug: str) -> dict[str, Any]:
        cfg = self.get_config(slug)
        d = self.project_dir(slug)
        stories = self.stories(slug).ids()
        outputs = [f for f in (d / "output").glob("*.mp4")] if (d / "output").is_dir() else []
        return {
            "slug": slug, "name": cfg.name, "preset": cfg.preset, "description": cfg.description,
            "path": str(d), "story_count": len(stories), "reel_count": len(outputs),
            "created_at": cfg.created_at, "updated_at": cfg.updated_at,
        }

    def list(self) -> list[dict[str, Any]]:
        out = []
        for slug in self.slugs():
            try:
                out.append(self.summary(slug))
            except Exception:
                continue
        return out

    # ------------------------------------------------------------- prompts
    def read_prompt(self, slug: str, name: str) -> str:
        if name not in PROMPT_FILES:
            raise NotFound(f"Unknown prompt '{name}'.")
        f = self.project_dir(slug) / "prompts" / name
        if f.is_file():
            return f.read_text(encoding="utf-8")
        return PROMPT_FILES[name]

    def prompts(self, slug: str) -> dict[str, str]:
        return {name: self.read_prompt(slug, name) for name in PROMPT_FILES}

    def write_prompt(self, slug: str, name: str, content: str) -> None:
        if name not in PROMPT_FILES:
            raise NotFound(f"Unknown prompt '{name}'.")
        if len(content) > 50_000:
            raise ValidationFailed("Prompt is too long (max 50,000 characters).")
        atomic_write_text(self.project_dir(slug) / "prompts" / name, content)

    def reset_prompt(self, slug: str, name: str) -> str:
        if name not in PROMPT_FILES:
            raise NotFound(f"Unknown prompt '{name}'.")
        f = self.project_dir(slug) / "prompts" / name
        if f.exists():
            f.unlink()
        return PROMPT_FILES[name]

    # ------------------------------------------------------ brief templates
    def brief_templates(self, slug: str) -> list[dict[str, Any]]:
        d = self.project_dir(slug) / "prompts" / "brief_templates"
        out = []
        for f in sorted(d.glob("*.json")) if d.is_dir() else []:
            data = read_json(f)
            if isinstance(data, dict):
                out.append({"name": f.stem, "brief": data})
        return out

    def save_brief_template(self, slug: str, name: str, brief: dict[str, Any]) -> str:
        tname = slugify(name)
        d = self.project_dir(slug) / "prompts" / "brief_templates"
        d.mkdir(parents=True, exist_ok=True)
        brief = {k: v for k, v in brief.items() if k not in ("created_at", "updated_at")}
        atomic_write_json(d / f"{tname}.json", brief)
        return tname

    def delete_brief_template(self, slug: str, name: str) -> None:
        validate_slug(name, "template name")
        f = safe_join(self.project_dir(slug), f"prompts/brief_templates/{name}.json")
        if f.is_file():
            f.unlink()

    # -------------------------------------------------------------- assets
    def list_assets(self, slug: str, kind: str) -> list[dict[str, Any]]:
        spec = ASSET_KINDS.get(kind)
        if not spec:
            raise NotFound(f"Unknown asset kind '{kind}'.")
        d = self.project_dir(slug) / spec["dir"]
        if not d.is_dir():
            return []
        return [
            {"name": f.name, "size": f.stat().st_size, "path": f"{spec['dir']}/{f.name}"}
            for f in sorted(d.iterdir()) if f.is_file() and f.suffix.lower() in spec["ext"]
        ]

    def save_asset(self, slug: str, kind: str, filename: str, data: bytes) -> dict[str, Any]:
        spec = ASSET_KINDS.get(kind)
        if not spec:
            raise NotFound(f"Unknown asset kind '{kind}'.")
        name = sanitize_filename(filename, default=kind)
        ext = Path(name).suffix.lower()
        if ext not in spec["ext"]:
            raise ValidationFailed(f"File type '{ext or '?'}' is not allowed for {kind}. Allowed: {', '.join(sorted(spec['ext']))}.")
        if len(data) > spec["max_mb"] * 1024 * 1024:
            raise ValidationFailed(f"File is too large (max {spec['max_mb']} MB).")
        if kind == "logo":
            name = f"logo{ext}"
        d = self.project_dir(slug) / spec["dir"]
        d.mkdir(parents=True, exist_ok=True)
        target = safe_join(d, name)
        from ..util.atomic import atomic_write_bytes

        atomic_write_bytes(target, data)
        if kind == "logo":
            cfg = self.get_config(slug)
            cfg.brand.logo_file = name
            self.save_config(slug, cfg)
        return {"name": name, "size": len(data), "path": f"{spec['dir']}/{name}"}

    def delete_asset(self, slug: str, kind: str, filename: str) -> None:
        spec = ASSET_KINDS.get(kind)
        if not spec:
            raise NotFound(f"Unknown asset kind '{kind}'.")
        target = safe_join(self.project_dir(slug) / spec["dir"], filename)
        if target.suffix.lower() not in spec["ext"]:
            raise ValidationFailed("Not an asset file.")
        if not target.is_file():
            raise NotFound(f"{filename} not found.")
        target.unlink()

    # ------------------------------------------------------------- outputs
    def outputs(self, slug: str) -> list[dict[str, Any]]:
        d = self.project_dir(slug) / "output"
        if not d.is_dir():
            return []
        groups: dict[str, dict[str, Any]] = {}
        for f in sorted(d.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
            if not f.is_file() or f.suffix.lower() not in OUTPUT_EXT:
                continue
            g = groups.setdefault(f.stem, {"name": f.stem, "files": {}, "mtime": f.stat().st_mtime})
            g["files"][f.suffix.lower().lstrip(".")] = f"output/{f.name}"
            g["mtime"] = max(g["mtime"], f.stat().st_mtime)
        return sorted(groups.values(), key=lambda g: g["mtime"], reverse=True)

    def project_file(self, slug: str, relpath: str) -> Path:
        """Resolve a project-level file for serving (outputs and assets only)."""
        rel = relpath.replace("\\", "/")
        if not re.match(r"^(output|assets)/", rel):
            raise ValidationFailed("Only output/ and assets/ files can be served.")
        return safe_join(self.project_dir(slug), rel)

    # -------------------------------------------------------------- recent
    def recent(self, limit: int = 12) -> dict[str, list[dict[str, Any]]]:
        stories: list[dict[str, Any]] = []
        reels: list[dict[str, Any]] = []
        for slug in self.slugs():
            try:
                cfg = self.get_config(slug)
                for s in self.stories(slug).list():
                    s["project_name"] = cfg.name
                    stories.append(s)
                    if s["has_final"]:
                        reels.append(s)
            except Exception:
                continue
        stories.sort(key=lambda s: s.get("updated_at") or 0, reverse=True)
        reels.sort(key=lambda s: s.get("updated_at") or 0, reverse=True)
        return {"stories": stories[:limit], "reels": reels[:limit]}

    def delete_story(self, slug: str, story_id: str, *, delete_exports: bool = True) -> dict[str, Any]:
        """Permanently remove one story: its folder (brief, script, audio, keyframes, clips, temp renders, final video,
        logs) and, optionally, the exported copies in the project's ``output/`` folder.

        Only paths strictly inside ``projects/<slug>/stories/<story_id>`` (and files in ``output/`` whose name carries
        this story id) are touched; symlinks are never followed.
        """
        stories = self.stories(slug)
        paths = stories.paths(story_id)                       # validates the id and that the story exists
        root = paths.root
        stories_dir = stories.dir.resolve()
        if root.is_symlink() or root.resolve().parent != stories_dir:
            raise ValidationFailed("Refusing to delete a story folder outside this project's stories folder.")
        freed = 0
        for f in root.rglob("*"):
            try:
                if f.is_file() and not f.is_symlink():
                    freed += f.stat().st_size
            except OSError:
                pass
        removed_exports: list[str] = []
        if delete_exports:
            out_dir = paths.project_dir / "output"
            if out_dir.is_dir():
                for f in out_dir.iterdir():
                    if f.is_file() and not f.is_symlink() and f"_{story_id}_" in f.name and f.name[:1].isdigit():
                        freed += f.stat().st_size
                        f.unlink()
                        removed_exports.append(f.name)
        try:
            shutil.rmtree(root)
        except OSError as exc:
            raise ReelForgeError(f"Could not delete {root.name}: {exc.strerror or exc}. Close any program that has "
                                 "its files open and try again.", code="delete_failed", status=500) from exc
        return {"freed_bytes": freed, "removed_exports": removed_exports}

    def delete_story_temp(self, slug: str, story_id: str) -> int:
        """Remove a story's temp/ folder (cached segments). Returns bytes freed."""
        p = self.stories(slug).paths(story_id)
        freed = sum(f.stat().st_size for f in p.temp.rglob("*") if f.is_file())
        shutil.rmtree(p.temp, ignore_errors=True)
        p.temp.mkdir(parents=True, exist_ok=True)
        return freed


def _preset_ids() -> set[str]:
    from .presets import PRESETS

    return set(PRESETS)


_PROJECT_README = """# {name}

ReelForge project folder `{slug}`. Everything for this story type lives here:

- `config.json` – defaults for new stories (tone, voice, style, captions, music) and model overrides
- `prompts/` – prompt templates used by the script writer (edit them to tune this series)
- `stories/story_NNN/` – one folder per story: brief, script, audio, images, clips, subtitles, final video, logs
- `assets/` – background music, fonts and logo for this series
- `models/` – project-specific ComfyUI workflows, voices and LoRAs (large shared models stay in the app `models/` folder)
- `output/` – exported reels, ready to upload
"""
