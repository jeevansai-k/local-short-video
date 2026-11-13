"""Text helpers: sentence splitting, word/syllable counting, keyword extraction."""

from __future__ import annotations

import re
import unicodedata

_SENTENCE_RE = re.compile(r"(?<=[.!?…。！？])[\"'”’)]*\s+|(?<=[。！？])")
_WORD_RE = re.compile(r"\S+")
_VOWEL_GROUPS = re.compile(r"[aeiouy]+", re.I)

STOPWORDS = set(
    """a an the and or but if then so of to in on at by for with from into over under about as is are was were
    be been being it its this that these those there their they them he she his her we our you your i me my
    not no yes do does did done have has had will would can could should may might must just very really
    what when where who whom why how which while than too also only even more most much many some any all
    each every one two three story video reel about make made short""".split()
)


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def is_cjk_char(ch: str) -> bool:
    try:
        name = unicodedata.name(ch)
    except ValueError:
        return False
    return any(k in name for k in ("CJK", "HIRAGANA", "KATAKANA", "HANGUL"))


def is_cjk_text(text: str) -> bool:
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return False
    return sum(1 for c in chars if is_cjk_char(c)) / len(chars) > 0.3


def split_sentences(text: str) -> list[str]:
    text = normalize_ws(text)
    if not text:
        return []
    parts = [p.strip() for p in _SENTENCE_RE.split(text) if p and p.strip()]
    return parts or [text]


def words(text: str) -> list[str]:
    text = normalize_ws(text)
    if is_cjk_text(text):
        # CJK: treat each character (excluding spaces) as a "word" unit, keep
        # trailing punctuation attached to the previous unit.
        units: list[str] = []
        for ch in text:
            if ch.isspace():
                continue
            if units and unicodedata.category(ch).startswith("P"):
                units[-1] += ch
            else:
                units.append(ch)
        return units
    return _WORD_RE.findall(text)


def count_syllables(word: str) -> int:
    w = re.sub(r"[^a-zA-Z]", "", word).lower()
    if not w:
        # digits/non-latin: approximate by length
        core = re.sub(r"\W", "", word)
        return max(1, len(core) // 2) if core else 1
    if len(w) <= 3:
        return 1
    w = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", w)
    w = re.sub(r"^y", "", w)
    return max(1, len(_VOWEL_GROUPS.findall(w)))


def word_count(text: str) -> int:
    return len(words(text))


def trailing_pause_weight(word: str) -> float:
    """Relative pause after a word, used for timing estimates."""
    w = word.rstrip("\"'”’)]")
    if w.endswith(("...", "…")):
        return 2.2
    if w.endswith((".", "!", "?", "。", "！", "？")):
        return 1.8
    if w.endswith((",", ";", ":", "—", "–", "、", "，")):
        return 1.0
    return 0.0


def keywords(text: str, limit: int = 6) -> list[str]:
    tokens = re.findall(r"[A-Za-z][A-Za-z'-]{2,}", text or "")
    seen: dict[str, int] = {}
    order: list[str] = []
    for t in tokens:
        k = t.lower().strip("'-")
        if k in STOPWORDS or len(k) < 3:
            continue
        if k not in seen:
            order.append(k)
            seen[k] = 0
        seen[k] += 1
    first = {k: i for i, k in enumerate(order)}
    order.sort(key=lambda k: (-seen[k], first[k]))
    return order[:limit]


def truncate(text: str, n: int) -> str:
    text = normalize_ws(text)
    return text if len(text) <= n else text[: max(0, n - 1)].rstrip() + "…"


def title_case(text: str) -> str:
    small = {"a", "an", "the", "and", "or", "of", "in", "on", "to", "for", "at", "by"}
    out = []
    for i, w in enumerate(normalize_ws(text).split(" ")):
        out.append(w if (i and w.lower() in small) else (w[:1].upper() + w[1:]))
    return " ".join(out)
