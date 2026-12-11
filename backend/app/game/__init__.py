"""Game mode: pull Japanese text out of a running game and feed it to every open copy of the app.

Text comes from a screenshot of a saved screen region read by a local OCR model (triggered by a
global hotkey, the app's Capture button, or a watcher that notices the text change), or from the
clipboard (text hookers such as Textractor copy each line there).
"""


class GameError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status
