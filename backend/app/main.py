"""Sakubun Desk API. Serves the built React app from frontend/dist when it exists."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import ai, analyzer, config, dictionary, grammar, llm, reading, version
from .game import GameError
from .game import routes as game


@asynccontextmanager
async def lifespan(_: FastAPI):
    dictionary.ensure_built()
    grammar.load()
    analyzer.analyze("準備")          # load the tokenizer now, not on the first request
    game.hub.bind_loop(asyncio.get_running_loop())
    if config.GAME_ENABLED:
        game.hub.start()
    yield
    game.hub.stop()


app = FastAPI(title="Sakubun Desk", lifespan=lifespan)


@app.exception_handler(ai.AIError)
@app.exception_handler(GameError)
async def known_error(_, exc):
    return JSONResponse(status_code=exc.status, content={"code": exc.code, "message": exc.message})


@app.exception_handler(Exception)
async def unexpected_error(_, exc):
    """A bug rather than a known problem: say what happened instead of a bare "Internal Server Error".
    The full traceback still goes to the server window."""
    return JSONResponse(status_code=500, content={"code": "server_error", "message":
                        f"Something went wrong on the server ({type(exc).__name__}: {exc}). "
                        "The details are in the Sakubun Desk window."})


SERVER = None   # the running uvicorn server, set by __main__ when started normally


@app.post("/api/shutdown")
def shutdown(request: Request):
    """Stop the server. Only for the launcher on this same computer (after an update)."""
    if request.client is None or request.client.host not in ("127.0.0.1", "::1"):
        raise HTTPException(403, "Only allowed from this computer")
    if SERVER is None:
        raise HTTPException(409, "This server wasn't started by the launcher")
    SERVER.should_exit = True
    return {"ok": True}


app.include_router(game.router)


class TextIn(BaseModel):
    text: str = Field(max_length=20000)


class WritingIn(BaseModel):
    text: str = Field(min_length=1, max_length=6000)
    intent: str = Field(default="", max_length=3000)


class TranslateIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class ExplainIn(BaseModel):
    sentence: str = Field(min_length=1, max_length=1000)
    context: str = Field(default="", max_length=6000)
    guess: str = Field(default="", max_length=1000)      # the learner's own attempt at the meaning


class QuestionIn(BaseModel):
    question: str = Field(min_length=1, max_length=500)


@app.get("/api/status")
def status():
    return {"ai": llm.status(),
            "dictionary": {"entries": dictionary.count()}, "grammar": {"entries": len(grammar.ENTRIES)},
            "game": {"enabled": config.GAME_ENABLED}, "version": version.VERSION, "boot": config.BOOT}


# ---- readings ----
@app.post("/api/analyze")
def analyze(body: TextIn):
    """Text -> words with readings, for the furigana preview."""
    return {"items": analyzer.analyze(body.text)}


@app.post("/api/read")
def read(body: TextIn):
    """Text -> sentences, each with its words and the reference patterns spotted in it."""
    return {"sentences": reading.read(body.text)}


# ---- dictionary ----
@app.get("/api/dict/search")
def dict_search(q: str = Query("", max_length=200), dir: str = Query("auto", pattern="^(auto|je|ej)$"),
                cls: str = Query("", max_length=8), base: str = Query("", max_length=200)):
    return dictionary.search(q, dir, cls, base)


@app.get("/api/kanji/levels")
def kanji_levels():
    return dictionary.kanji_levels()


# ---- grammar ----
@app.get("/api/grammar/meta")
def grammar_meta():
    return grammar.meta()


@app.get("/api/grammar")
def grammar_search(q: str = Query("", max_length=200), source: str = "", lesson: int | None = None, category: str = ""):
    return {"items": grammar.search(q, source, lesson, category)}


@app.get("/api/grammar/for-word")
def grammar_for_word(base: str = Query(max_length=100), surface: str = Query("", max_length=100)):
    return {"items": grammar.for_word(base, surface or base)}


@app.get("/api/grammar/entry/{gid}")
def grammar_entry(gid: str):
    entry = grammar.detail(gid)
    if not entry:
        raise HTTPException(404, "No such grammar entry")
    return entry


# ---- Claude ----
@app.post("/api/ai/check")
def ai_check(body: WritingIn):
    return ai.check(body.text, body.intent.strip())


@app.post("/api/ai/meaning")
def ai_meaning(body: WritingIn):
    return ai.meaning(body.text, body.intent.strip())


@app.post("/api/ai/explain")
def ai_explain(body: ExplainIn):
    return ai.explain(body.sentence.strip(), body.context, body.guess.strip())


_translations: dict[str, dict] = {}


@app.post("/api/ai/translate")
def ai_translate(body: TranslateIn):
    """A plain translation of one line; remembered, since the overlay asks again whenever the line is pointed at."""
    text = body.text.strip()
    if text not in _translations:
        if len(_translations) >= 500:
            _translations.pop(next(iter(_translations)))
        _translations[text] = ai.translate(text)
    return _translations[text]


@app.post("/api/ai/grammar")
def ai_grammar(body: QuestionIn):
    return ai.ask_grammar(body.question.strip())


if config.FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=config.FRONTEND_DIST, html=True), name="frontend")
