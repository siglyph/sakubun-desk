"""Turn a piece of Japanese text into the sentence breakdown the Read and Play views show."""
from __future__ import annotations

from . import analyzer, dictionary, grammar



def read(text: str) -> list[dict]:
    """Sentences, each with its words and the reference patterns spotted in it."""
    return [{"text": s["text"], "items": analyzer.analyze(s["text"]),
             "detected": [grammar.brief(g) for g in grammar.detect(s["text"])]}
            for s in analyzer.split_sentences(text)]


def _entry_for(word: dict) -> dict | None:
    """The dictionary entry a word in a text most likely is."""
    found = dictionary.exact_entries(word["base"], word["cls"], limit=5)
    if not found:
        return None
    # A word that isn't conjugated has the tokenizer's reading: prefer the entry read that way
    # (先 in 先に is さき, not さっき).
    heard = analyzer.to_hira(word["reading"]) if word["s"] == word["base"] else ""
    return next((e for e in found if heard and heard in (analyzer.to_hira(k) for k in e["kana"])), found[0])


def _short_gloss(entry: dict, limit: int = 70) -> str:
    gloss = ""
    for part in (entry["senses"][0]["gloss"].split("; ") if entry["senses"] else []):
        if gloss and len(gloss) + len(part) > limit:
            break
        gloss = f"{gloss}; {part}" if gloss else part
    return gloss


def with_meanings(sentences: list[dict]) -> list[dict]:
    """Add to each word what it means (first dictionary sense) and its dictionary form with readings.

    For the overlay, which shows no English until a word is clicked: the click then needs no request.
    `head` is the dictionary form as ruby parts; a word written in kana in the text stays in kana.
    """
    seen: dict[tuple, tuple] = {}
    for s in sentences:
        for it in s["items"]:
            if it["t"] != "w" or not analyzer.JP_RE.search(it["s"]):
                continue
            key = (it["base"], it["cls"], it["reading"] if it["s"] == it["base"] else "")
            if key not in seen:
                entry = _entry_for(it)
                seen[key] = (_short_gloss(entry) if entry else "",
                             entry["head"] if entry and entry["kanji"] and analyzer.has_kanji(it["base"]) else [[it["base"], None]])
            it["gloss"], it["head"] = seen[key]
    return sentences
