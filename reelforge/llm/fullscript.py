"""Turn a pasted, finished script into scenes - deterministically, without any model.

Recognised structure, in this order:

1. explicit markers: ``[Scene 2]``, ``Scene 3:``, ``SHOT 4 -`` ...
2. timestamps at the start of a line: ``0:05``, ``[00:12]``, ``0:05 - 0:11`` (also give each scene a duration hint)
3. paragraphs separated by blank lines (tiny ones are merged, very long ones are split at sentence ends)
4. anything else: balanced groups of sentences (``split_into_scenes``)

The narration is never rewritten: only markers / timestamps / a leading ``Title:`` line are removed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..util.text import split_sentences, word_count
from .splitter import scene_count_for, split_into_scenes

MAX_SCENES = 24
MIN_WORDS = 6        # paragraphs shorter than this are merged into a neighbour
MAX_WORDS = 55       # paragraphs longer than this are split at sentence ends

_TITLE = re.compile(r"^\s*(?:title|titel|titre)\s*[:\-–]\s*(.+?)\s*$", re.I)
_MARKER = re.compile(r"^\s*[\[(]?\s*(?:scene|shot|segment|part|beat)\b\s*#?\s*\d*\s*[\])]?\s*[:.\-–—]*\s*(.*)$", re.I)
_TIME = r"(?:\d{1,2}:)?\d{1,2}:\d{2}(?:\.\d+)?"
_STAMP = re.compile(rf"^\s*[\[(]?\s*({_TIME})(?:\s*[-–—>]+\s*({_TIME}))?\s*[\])]?\s*[:\-–—]?\s+(.*)$|"
                    rf"^\s*[\[(]?\s*({_TIME})(?:\s*[-–—>]+\s*({_TIME}))?\s*[\])]?\s*$")


@dataclass
class ParsedScript:
    title: str | None
    scenes: list[str]
    hints: list[float | None] = field(default_factory=list)
    method: str = "sentences"


def _seconds(ts: str) -> float:
    parts = [float(p) for p in ts.split(":")]
    out = 0.0
    for p in parts:
        out = out * 60 + p
    return out


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def looks_like_full_script(text: str) -> bool:
    """Heuristic for the UI: long-form text, several paragraphs, or scene / timestamp markers."""
    t = (text or "").strip()
    if not t:
        return False
    words = word_count(t)
    paragraphs = [p for p in re.split(r"\n\s*\n", t) if p.strip()]
    markers = sum(1 for ln in t.splitlines() if _MARKER.match(ln) and re.match(r"\s*[\[(]?\s*(scene|shot)", ln, re.I)
                  or _STAMP.match(ln))
    return markers >= 2 or len(paragraphs) >= 3 or words >= 90


def _merge_small(blocks: list[str]) -> list[str]:
    out: list[str] = []
    for b in blocks:
        if out and word_count(out[-1]) < MIN_WORDS:
            out[-1] = f"{out[-1]} {b}"
        else:
            out.append(b)
    if len(out) > 1 and word_count(out[-1]) < MIN_WORDS:
        out[-2] = f"{out[-2]} {out[-1]}"
        out.pop()
    return out


def _split_long(block: str) -> list[str]:
    if word_count(block) <= MAX_WORDS:
        return [block]
    chunks: list[str] = []
    cur: list[str] = []
    for s in split_sentences(block):
        if cur and word_count(" ".join(cur + [s])) > MAX_WORDS * 0.8:
            chunks.append(" ".join(cur))
            cur = []
        cur.append(s)
    if cur:
        chunks.append(" ".join(cur))
    return chunks or [block]


def _cap(blocks: list[str]) -> list[str]:
    while len(blocks) > MAX_SCENES:   # merge the shortest adjacent pair until it fits
        i = min(range(len(blocks) - 1), key=lambda k: word_count(blocks[k]) + word_count(blocks[k + 1]))
        blocks[i:i + 2] = [f"{blocks[i]} {blocks[i + 1]}"]
    return blocks


def parse_full_script(text: str, target_duration_s: float = 45) -> ParsedScript:
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    title: str | None = None
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and (m := _TITLE.match(lines[0])):
        title = _clean(m.group(1))
        lines.pop(0)

    # 1 + 2: marker / timestamp driven
    blocks: list[list[str]] = []
    starts: list[float | None] = []
    kind = ""
    for ln in lines:
        mm = _MARKER.match(ln) if _MARKER.match(ln) and re.match(r"\s*[\[(]?\s*(scene|shot|segment|part|beat)\b", ln, re.I) else None
        st = _STAMP.match(ln)
        if mm and (not kind or kind == "markers"):
            kind = "markers"
            blocks.append([mm.group(1)] if mm.group(1).strip() else [])
            starts.append(None)
        elif st and (not kind or kind == "timestamps"):
            kind = "timestamps"
            begin = st.group(1) or st.group(4)
            rest = st.group(3) or ""
            blocks.append([rest] if rest.strip() else [])
            starts.append(_seconds(begin))
        elif blocks:
            blocks[-1].append(ln)
        else:
            blocks.append([ln])
            starts.append(None)
    if kind:
        pairs = [(_clean(" ".join(b)), s) for b, s in zip(blocks, starts, strict=False)]
        pairs = [(t, s) for t, s in pairs if t]
        texts = [t for t, _ in pairs]
        hints: list[float | None] = []
        if kind == "timestamps":
            for i, (_, s) in enumerate(pairs):
                nxt = pairs[i + 1][1] if i + 1 < len(pairs) else None
                hints.append(round(nxt - s, 2) if s is not None and nxt is not None and nxt > s else None)
        else:
            hints = [None] * len(texts)
        if texts:
            while len(texts) > MAX_SCENES:
                i = min(range(len(texts) - 1), key=lambda k: word_count(texts[k]) + word_count(texts[k + 1]))
                texts[i:i + 2] = [f"{texts[i]} {texts[i + 1]}"]
                hints[i:i + 2] = [None]
            return ParsedScript(title, texts, hints, kind)

    # 3: paragraphs
    body = "\n".join(lines).strip()
    paragraphs = [_clean(p) for p in re.split(r"\n\s*\n", body) if p.strip()]
    if len(paragraphs) >= 2:
        merged = _merge_small(paragraphs)
        scenes = _cap([c for p in merged for c in _split_long(p)])
        return ParsedScript(title, scenes, [None] * len(scenes), "paragraphs")

    # 4: sentences
    flat = _clean(body)
    scenes = split_into_scenes(flat, scene_count_for(target_duration_s)) or ([flat] if flat else [])
    return ParsedScript(title, scenes, [None] * len(scenes), "sentences")
