"""Reading Japanese out of a cropped screenshot with manga-ocr, a local model."""
from __future__ import annotations

import importlib.util
import threading


class MangaOcrEngine:
    """Loads the model on first use (several seconds; it is downloaded once, about 450 MB).

    manga-ocr reads one block of text, so it is given the dialogue box, never the whole screen,
    and `layout.prepare` first trims and re-wraps that box into a shape the model reads well.
    It uses the GPU when the installed PyTorch has CUDA.
    """
    name = "manga-ocr"

    def __init__(self):
        self.state = "not_loaded"        # not_loaded | loading | ready | error
        self.error = ""
        self._model = None
        self._lock = threading.Lock()

    def available(self) -> str:
        return "" if importlib.util.find_spec("manga_ocr") else "the manga-ocr package is not installed"

    def load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            self.state = "loading"
            try:
                from manga_ocr import MangaOcr
                self._model = MangaOcr()
                self.state, self.error = "ready", ""
            except Exception as e:       # missing package, no network for the first download, out of memory…
                self.state, self.error = "error", f"{type(e).__name__}: {e}"
                raise

    def read(self, image) -> str:
        self.load()
        from . import layout              # needs numpy, which arrives with manga-ocr
        return self._model(layout.prepare(image))
