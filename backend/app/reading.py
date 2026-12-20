"""Turn a piece of Japanese text into the sentence breakdown the Read and Play views show."""
from __future__ import annotations

from . import analyzer, dictionary, grammar

MEANING_CLASSES = ("n", "v", "adj", "adv")
MEANING_SKIP_LABELS = ("prefix", "suffix", "number")
# Words too common to be worth a line in the overlay's word list.
COMMON = {"する", "いる", "ある", "なる", "くる", "来る", "いう", "言う", "こと", "もの", "の", "ん", "これ", "それ", "あれ", "ここ",
          "そこ", "あそこ", "この", "その", "あの", "どう", "そう", "こう", "よう", "私", "僕", "俺", "あなた", "君"}


def read(text: str) -> list[dict]:
    """Sentences, each with its words and the reference patterns spotted in it."""
    return [{"text": s["text"], "items": analyzer.analyze(s["text"]),
             "detected": [grammar.brief(g) for g in grammar.detect(s["text"])]}
            for s in analyzer.split_sentences(text)]


def meanings(sentences: list[dict], limit: int = 10) -> list[dict]:
    """The words of some sentences with what they mean (first dictionary sense), for a quick look.

    Content words only (nouns, verbs, adjectives, adverbs), each once, in reading order, without the most
    common ones. For a conjugated word, `steps` says how it was changed (causative, て-form, …).
    """
    out, seen = [], set()
    for s in sentences:
        for it in s["items"]:
            if it["t"] != "w" or it["cls"] not in MEANING_CLASSES or it["label"] in MEANING_SKIP_LABELS:
                continue
            if it["base"] in seen or it["base"] in COMMON or not analyzer.JP_RE.search(it["s"]):
                continue
            seen.add(it["base"])
            found = dictionary.exact_entries(it["base"], it["cls"], limit=5)
            if not found:
                continue
            # A word that isn't conjugated has the tokenizer's reading: prefer the entry read that way
            # (先 in 先に is さき, not さっき).
            heard = analyzer.to_hira(it["reading"]) if it["s"] == it["base"] else ""
            entry = next((e for e in found if heard and heard in (analyzer.to_hira(k) for k in e["kana"])), found[0])
            gloss = ""
            for part in (entry["senses"][0]["gloss"].split("; ") if entry["senses"] else []):
                if gloss and len(gloss) + len(part) > 60:
                    break
                gloss = f"{gloss}; {part}" if gloss else part
            steps = [st if isinstance(st, str) else (st.get("label") or st.get("jp", "")) for st in it["steps"]]
            out.append({"s": it["s"], "base": it["base"], "parts": it["parts"],
                        # A word written in kana in the text is shown that way, not with the dictionary's kanji.
                        "head": entry["head"] if entry["kanji"] and analyzer.has_kanji(it["base"]) else [[it["base"], None]],
                        "gloss": gloss, "steps": [st for st in steps if st], "cls": it["cls"],
                        "item": it})                  # the word as it is in the text, for looking it up
            if len(out) >= limit:
                return out
    return out
