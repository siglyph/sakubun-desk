"""Turn a piece of Japanese text into the sentence breakdown the Read and Play views show."""
from __future__ import annotations

from . import analyzer, grammar


def read(text: str) -> list[dict]:
    """Sentences, each with its words and the reference patterns spotted in it."""
    return [{"text": s["text"], "items": analyzer.analyze(s["text"]),
             "detected": [grammar.brief(g) for g in grammar.detect(s["text"])]}
            for s in analyzer.split_sentences(text)]
