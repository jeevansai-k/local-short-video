"""Stage 12: export the final reel and its publishing files."""

from __future__ import annotations

import shutil

from ..errors import ReelForgeError
from ..media.thumbnail import make_thumbnail
from ..security import slugify
from ..util.atomic import atomic_write_json, atomic_write_text
from ..util.timefmt import now_iso, today_stamp
from .common import StageResult, scene_file
from .context import RunContext


def publish_text(script) -> str:
    p = script.publish
    tags = " ".join(p.hashtags)
    return f"{p.title or script.title}\n\n{p.description}\n\n{tags}\n".strip() + "\n"


def run_export(ctx: RunContext) -> StageResult:
    script = ctx.script()
    final = ctx.paths.final
    video = final / "reel.mp4"
    if not video.is_file():
        raise ReelForgeError("final/reel.mp4 is missing; run the assembly stage first.")
    w, h = ctx.out_size
    # thumbnail
    thumb_scene = script.publish.thumbnail_scene
    idx = 1
    if thumb_scene:
        for i, s in enumerate(script.scenes, start=1):
            if s.id == thumb_scene:
                idx = i
    src = ctx.paths.images / scene_file(idx, "png")
    if not src.is_file():
        src = ctx.paths.images / scene_file(1, "png")
    ctx.progress(0.2, "Creating thumbnail")
    if src.is_file():
        make_thumbnail(src, final / "thumbnail.jpg", script.publish.thumbnail_text or script.title, w, h)
    # captions + metadata
    for ext in ("srt", "vtt"):
        sub = ctx.paths.subtitles / f"captions.{ext}"
        if sub.is_file():
            shutil.copy2(sub, final / f"captions.{ext}")
    meta = {
        "title": script.publish.title or script.title,
        "description": script.publish.description,
        "hashtags": script.publish.hashtags,
        "thumbnail_text": script.publish.thumbnail_text,
        "language": script.language,
        "story": ctx.story_id,
        "project": ctx.project,
        "exported_at": now_iso(),
        "files": {"video": "reel.mp4", "captions_srt": "captions.srt", "captions_vtt": "captions.vtt",
                  "thumbnail": "thumbnail.jpg"},
    }
    atomic_write_json(final / "metadata.json", meta)
    atomic_write_text(final / "publish.txt", publish_text(script))
    # copy to the project output folder
    ctx.progress(0.6, "Copying to the project output folder")
    out_dir = ctx.paths.project_dir / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    base = f"{today_stamp()}_{ctx.story_id}_{slugify(script.title or 'reel', 40)}"
    copied = {}
    for src_name, ext in (("reel.mp4", "mp4"), ("captions.srt", "srt"), ("thumbnail.jpg", "jpg"),
                          ("publish.txt", "txt")):
        s = final / src_name
        if s.is_file():
            dst = out_dir / f"{base}.{ext}"
            shutil.copy2(s, dst)
            copied[ext] = f"output/{dst.name}"

    def mark(st) -> None:
        st.exported_at = now_iso()
        st.outputs.update({"video": "final/reel.mp4", "thumbnail": "final/thumbnail.jpg",
                           "srt": "final/captions.srt", "metadata": "final/metadata.json",
                           "publish": "final/publish.txt", "export_base": base})
    ctx.update_state(mark)
    ctx.progress(1.0, "Exported")
    return StageResult(message=f"Exported to output/{base}.mp4")
