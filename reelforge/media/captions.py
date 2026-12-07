"""Caption timing, chunking and SRT/VTT/ASS writers (with karaoke word highlight)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from ..schemas.brief import CaptionSettings
from ..schemas.state import WordTiming
from ..util.text import count_syllables, is_cjk_text, trailing_pause_weight, words
from ..util.timefmt import ass_time, srt_time, vtt_time


def estimate_word_timings(text: str, start: float, end: float) -> list[WordTiming]:
    """Distribute words over [start, end] weighted by syllables, with pauses at punctuation."""
    ws = words(text)
    if not ws:
        return []
    speech = [max(1.0, float(count_syllables(w))) for w in ws]
    pauses = [0.6 * trailing_pause_weight(w) for w in ws]
    pauses[-1] = 0.0
    total = sum(speech) + sum(pauses)
    span = max(0.05, end - start)
    unit = span / total
    out: list[WordTiming] = []
    t = start
    for w, s, p in zip(ws, speech, pauses, strict=True):
        w_end = t + s * unit
        out.append(WordTiming(w=w, start=round(t, 3), end=round(w_end, 3)))
        t = w_end + p * unit
    out[-1].end = round(end, 3)
    return out


@dataclass
class Chunk:
    words: list[WordTiming]
    start: float
    end: float
    lines: list[list[int]] = field(default_factory=list)  # word indices per line

    def text(self, cjk: bool = False) -> str:
        sep = "" if cjk else " "
        return "\n".join(sep.join(self.words[i].w for i in line) for line in self.lines)


_SENT_END = (".", "!", "?", "…", "。", "！", "？")


def build_chunks(
    word_timings: list[WordTiming],
    *,
    max_words: int = 4,
    max_chars_line: int = 18,
    max_lines: int = 2,
    min_dur: float = 0.6,
    max_dur: float = 2.6,
    cjk: bool | None = None,
) -> list[Chunk]:
    if not word_timings:
        return []
    if cjk is None:
        cjk = is_cjk_text("".join(w.w for w in word_timings))
    if cjk:
        max_chars_line = min(max_chars_line, 10)
        max_words = max(max_words, 12)
    sep = 0 if cjk else 1

    def text_len(ws: list[WordTiming]) -> int:
        return sum(len(w.w) for w in ws) + sep * max(0, len(ws) - 1)

    # 1) split into clauses at sentence ends / commas, 2) split each clause into
    #    evenly sized groups so no chunk is left with a single orphan word.
    clauses: list[list[WordTiming]] = []
    cur: list[WordTiming] = []
    for w in word_timings:
        cur.append(w)
        stripped = w.w.rstrip("\"'”’)]")
        if stripped.endswith(_SENT_END) or (stripped.endswith((",", ";", ":", "，", "、")) and len(cur) >= 3):
            clauses.append(cur)
            cur = []
    if cur:
        clauses.append(cur)

    chunks: list[list[WordTiming]] = []
    for clause in clauses:
        n = len(clause)
        dur = clause[-1].end - clause[0].start
        groups = max(
            math.ceil(n / max_words),
            math.ceil(text_len(clause) / (max_chars_line * max_lines)),
            math.ceil(dur / max_dur) if dur > 0 else 1,
            1,
        )
        groups = min(groups, n)
        base, extra = divmod(n, groups)
        i = 0
        for g in range(groups):
            size = base + (1 if g < extra else 0)
            chunks.append(clause[i:i + size])
            i += size

    out: list[Chunk] = []
    for ws in chunks:
        c = Chunk(words=ws, start=ws[0].start, end=ws[-1].end)
        c.lines = _split_lines(ws, max_chars_line, max_lines, sep)
        out.append(c)
    # minimum display time without overlapping the next chunk
    for i, c in enumerate(out):
        nxt = out[i + 1].start if i + 1 < len(out) else c.end + 1.0
        hold = min(0.35, max(0.0, nxt - c.end))
        c.end = c.end + hold
        if c.end - c.start < min_dur:
            c.end = min(nxt, c.start + min_dur)
        c.end = max(c.end, c.start + 0.05)
    return out


def _split_lines(ws: list[WordTiming], max_chars: int, max_lines: int, sep: int) -> list[list[int]]:
    idx = list(range(len(ws)))
    total = sum(len(w.w) for w in ws) + sep * max(0, len(ws) - 1)
    if total <= max_chars or len(ws) == 1 or max_lines < 2:
        return [idx]
    best, best_diff = 1, 10**9
    for k in range(1, len(ws)):
        a = sum(len(w.w) for w in ws[:k]) + sep * (k - 1)
        b = total - a - sep
        diff = max(a, b)
        if diff < best_diff:
            best, best_diff = k, diff
    return [idx[:best], idx[best:]]


# ------------------------------------------------------------------ writers
def to_srt(chunks: list[Chunk], uppercase: bool = False) -> str:
    cjk = _is_cjk_chunks(chunks)
    lines = []
    for i, c in enumerate(chunks, start=1):
        text = c.text(cjk)
        lines.append(f"{i}\n{srt_time(c.start)} --> {srt_time(c.end)}\n{text.upper() if uppercase else text}\n")
    return "\n".join(lines)


def to_vtt(chunks: list[Chunk], uppercase: bool = False) -> str:
    cjk = _is_cjk_chunks(chunks)
    out = ["WEBVTT", ""]
    for c in chunks:
        text = c.text(cjk)
        out.append(f"{vtt_time(c.start)} --> {vtt_time(c.end)}")
        out.append(text.upper() if uppercase else text)
        out.append("")
    return "\n".join(out)


def _is_cjk_chunks(chunks: list[Chunk]) -> bool:
    return is_cjk_text("".join(w.w for c in chunks for w in c.words))


CAPTION_STYLES: dict[str, dict] = {
    "bold_pop": {"font": "Arial", "size": 86, "bold": True, "primary": "&H00FFFFFF", "outline_col": "&H00000000",
                 "back": "&H64000000", "outline": 6, "shadow": 2, "highlight": "&H0000E5FF", "pop": True},
    "clean": {"font": "Arial", "size": 72, "bold": True, "primary": "&H00FFFFFF", "outline_col": "&H00101010",
              "back": "&H80000000", "outline": 3, "shadow": 1, "highlight": "&H00FFD27A", "pop": False},
    "minimal": {"font": "Arial", "size": 60, "bold": False, "primary": "&H00FFFFFF", "outline_col": "&H00000000",
                "back": "&H00000000", "outline": 2, "shadow": 0, "highlight": "&H0080FFFF", "pop": False},
    "horror": {"font": "Georgia", "size": 80, "bold": True, "primary": "&H00EEEEEE", "outline_col": "&H00000000",
               "back": "&H96000000", "outline": 5, "shadow": 3, "highlight": "&H00281EDC", "pop": False},
}


def ass_escape(text: str) -> str:
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", "\\N")


def to_ass(chunks: list[Chunk], settings: CaptionSettings, width: int, height: int, *,
           overlays: list[tuple[float, float, str]] | None = None) -> str:
    style = CAPTION_STYLES.get(settings.style, CAPTION_STYLES["bold_pop"])
    scale = min(width, height) / 1080.0
    size = int(round((settings.font_size or style["size"]) * scale))
    font = settings.font or style["font"]
    if settings.position == "center":
        align, margin_v = 5, 0
    elif settings.position == "upper_third":
        align, margin_v = 8, int(height * 0.16)
    else:
        align, margin_v = 2, int(height * 0.27)
    margin_lr = int(width * 0.08)
    bold = -1 if style["bold"] else 0
    header = (
        "[Script Info]\n"
        "; Generated by ReelForge\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {width}\nPlayResY: {height}\n"
        "WrapStyle: 0\nScaledBorderAndShadow: yes\nYCbCr Matrix: TV.709\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding\n"
        f"Style: Caption,{font},{size},{style['primary']},{style['highlight']},{style['outline_col']},{style['back']},"
        f"{bold},0,0,0,100,100,0,0,1,{max(0, round(style['outline'] * scale, 1))},{max(0, round(style['shadow'] * scale, 1))},"
        f"{align},{margin_lr},{margin_lr},{margin_v},1\n"
        f"Style: Overlay,{font},{size},{style['primary']},{style['primary']},{style['outline_col']},{style['back']},"
        f"{bold},0,0,0,100,100,0,0,1,{max(0, round(style['outline'] * scale, 1))},"
        f"{max(0, round(style['shadow'] * scale, 1))},8,{margin_lr},{margin_lr},{int(height * 0.08)},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    cjk = _is_cjk_chunks(chunks)
    sep = "" if cjk else " "
    events: list[str] = []
    for c in chunks if settings.enabled else []:
        words_txt = [ass_escape(w.w.upper() if settings.uppercase else w.w) for w in c.words]
        if not settings.highlight_words or len(c.words) == 1 and not style["pop"]:
            events.append(_event(c.start, c.end, _join_lines(c, words_txt, None, None, sep), style, True))
            continue
        for j, w in enumerate(c.words):
            ev_start = c.start if j == 0 else w.start
            ev_end = c.words[j + 1].start if j + 1 < len(c.words) else c.end
            if ev_end <= ev_start:
                continue
            text = _join_lines(c, words_txt, j, style["highlight"], sep)
            events.append(_event(ev_start, ev_end, text, style, j == 0))
    for start, end, text in overlays or []:
        if text.strip() and end > start:
            events.append(f"Dialogue: 1,{ass_time(start)},{ass_time(end)},Overlay,,0,0,0,,{ass_escape(text.strip())}")
    return header + "\n".join(events) + "\n"


def _join_lines(c: Chunk, words_txt: list[str], hl: int | None, color: str | None, sep: str) -> str:
    out_lines = []
    for line in c.lines:
        parts = []
        for i in line:
            if hl is not None and i == hl and color:
                parts.append(f"{{\\c{color}}}{words_txt[i]}{{\\c}}")
            else:
                parts.append(words_txt[i])
        out_lines.append(sep.join(parts))
    return "\\N".join(out_lines)


def _event(start: float, end: float, text: str, style: dict, first: bool) -> str:
    prefix = ""
    if style.get("pop") and first:
        prefix = "{\\fscx112\\fscy112\\t(0,90,\\fscx100\\fscy100)}"
    return f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Caption,,0,0,0,,{prefix}{text}"
