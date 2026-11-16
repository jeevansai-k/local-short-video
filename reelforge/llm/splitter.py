"""Deterministic scene splitting (no LLM): used for full scripts when the model's answer is unusable and
as the fallback when an LLM keeps returning unusable output."""

from __future__ import annotations

from ..util.text import split_sentences, word_count

WORDS_PER_SECOND = 2.4


def scene_count_for(duration_s: float) -> int:
    return max(3, min(16, round(duration_s / 5.0)))


def target_words(duration_s: float) -> int:
    return int(round(duration_s * WORDS_PER_SECOND))


def split_into_scenes(text: str, n_scenes: int) -> list[str]:
    """Group sentences into ``n_scenes`` scenes with balanced word counts."""
    sentences = split_sentences(text)
    if not sentences:
        return []
    # very long single sentences: split on commas so scenes stay short
    expanded: list[str] = []
    for s in sentences:
        if word_count(s) > 30 and "," in s:
            parts = [p.strip() for p in s.split(",") if p.strip()]
            for i, p in enumerate(parts):
                expanded.append(p + ("," if i < len(parts) - 1 else ""))
        else:
            expanded.append(s)
    sentences = expanded
    n = max(1, min(n_scenes, len(sentences)))
    total = sum(word_count(s) for s in sentences)
    target = total / n
    scenes: list[str] = []
    cur: list[str] = []
    cur_words = 0
    remaining_scenes = n
    for i, s in enumerate(sentences):
        cur.append(s)
        cur_words += word_count(s)
        remaining_sentences = len(sentences) - i - 1
        must_close = remaining_sentences == remaining_scenes - 1
        if remaining_scenes > 1 and (cur_words >= target * 0.85 or must_close):
            scenes.append(" ".join(cur))
            cur, cur_words = [], 0
            remaining_scenes -= 1
    if cur:
        if scenes and remaining_scenes == 0:
            scenes[-1] += " " + " ".join(cur)
        else:
            scenes.append(" ".join(cur))
    return scenes
