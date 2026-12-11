# Sakubun Desk (作文)

A self-hosted web app for practicing Japanese writing and taking apart sentences from Japanese sources. React frontend, Python (FastAPI) backend.

- **Write (書く)**: one text box. Type Japanese, then "Read back" to see the same box with furigana, or "Check" when you're done. Problems are underlined with an explanation and a hint; the corrected version stays hidden until you ask for it. "What does this say?" translates what you actually wrote. No autocomplete and no suggestions while typing.
- **Read (読む)**: paste Japanese text to get a per-sentence breakdown: words coloured by part of speech, plus the grammar patterns spotted in each sentence. English can be hidden, shown, or held back until you've had a go: in "Guess first" mode you write what you think a sentence means, and Claude tells you what you got right and what you misread before showing the translation.
- **Play (遊ぶ)**: read the Japanese in a game as you play. The server screenshots the game's text box and reads it with a local OCR model when you press a hotkey, tap Capture, or let it watch for changes; lines copied by a text hooker (Textractor and similar) come in through the clipboard. Every device with the app open, a second monitor or your phone, shows each line as it arrives, with the same furigana, look-up and guess-first tools. Off by default; see "Play mode" below.
- **Look up (辞書 / 文法)**: tap any word, or press "Look up", and a drawer slides in with the dictionary (about 191,000 JMdict entries, searchable by Japanese, kana, rōmaji or English) and the grammar reference (470 entries following Genki I, Genki II and Tobira, searchable by pattern, rōmaji or English idea such as "or", "have to", "even if"). Furigana and display settings are in the same drawer.

Furigana, the dictionary, the grammar reference and the word-by-word breakdown run entirely on your machine. The writing check, translation and sentence explanations call the Claude API and need an Anthropic API key.

## Requirements

- Python 3.10 or newer
- Node.js 18 or newer (only to build the frontend)

## Setup

Run these once, from the repository root.

Build the frontend:

```bash
cd frontend
npm install
npm run build
cd ..
```

Install the backend (macOS / Linux):

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Install the backend (Windows PowerShell):

```powershell
cd backend
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Copy `.env.example` to `.env` in the repository root and add your `ANTHROPIC_API_KEY`. Skip this and the app still works, with the AI buttons reporting that no key is set.

## Run

From `backend/`, with the virtual environment active:

```bash
python -m app
```

Open http://localhost:8000. The first start takes a few extra seconds while it builds the dictionary database (`backend/data/dict.sqlite`, about 50 MB) from the JSON files.

### Reaching it from other devices

By default the server only answers on the computer it runs on. To use it from your phone or another machine on your LAN or tailnet, set `SAKUBUN_HOST=0.0.0.0` in `.env`, restart, and open `http://<that computer's address>:8000`.

There is no login. Anyone who can reach the port can use the app, and every AI request is billed to your API key, so only expose it on a network you trust (a Tailscale tailnet is a good fit) and never forward the port to the internet.

## Play mode (reading games)

Play mode runs on the PC the game runs on. It is off by default because it takes screenshots of that PC and reads its clipboard, and the app has no login.

**1. Install the extra packages** (in the backend's virtual environment):

```bash
pip install -r requirements-game.txt
```

This pulls in [manga-ocr](https://github.com/kha-white/manga-ocr), which needs PyTorch (a large install, several GB). The CPU is enough: a capture took about half a second on a CPU in testing, so a GPU build of PyTorch is optional. The first capture downloads the model (about 450 MB) from Hugging Face and takes a minute or so; after that it is cached and loads in a few seconds.

**2. Switch it on**: add `SAKUBUN_GAME=1` to `.env` and restart the server.

**3. Set the region**: open the Play tab, press "Set region", and drag a box around where the game shows its text. Save one region per game. The model reads one block of text, not a whole screen, so the box should cover the dialogue area and little else. The app trims the empty space, ignores the box's frame and any furigana printed above the line, and re-wraps long lines before reading, because the model misreads very wide strips of text.

**4. Capture**:

- **Hotkey** (default `Ctrl+Shift+J`, changeable in capture setup): press it in the game. Windows only.
- **Capture button**: the same thing from the app, including from your phone.
- **Auto-watch**: the server watches the region and reads it when the text changes and then holds still. Hands-free, but busy backgrounds behind the text can trigger extra reads.
- **Clipboard**: any Japanese text copied on the PC becomes a line. This is how text hookers such as Textractor deliver a visual novel's script, with no OCR errors.

If the reader gets a character wrong, "Fix text" on the line corrects it and re-analyzes.

Things to know:

- Run the game in **borderless windowed** mode. Exclusive fullscreen often screenshots as a black picture.
- Screenshot capture never touches the game's process. Text hookers do (they inject into the game), so do not use one on an online game with anti-cheat.
- With Play mode on, anyone who can reach the server can see screenshots of the PC and the Japanese text you copy. Keep `SAKUBUN_HOST` on `127.0.0.1` or a private network such as your tailnet.
- Captured lines are kept in memory only (the last 300) and are gone when the server restarts.

## Settings

All read from `.env` (see `.env.example`).

| Variable | Default | What it does |
|---|---|---|
| `ANTHROPIC_API_KEY` | none | Enables the AI features |
| `ANTHROPIC_WORKSPACE_ID` | none | Workspace to bill, needed only when the key is not tied to one workspace |
| `SAKUBUN_MODEL` | `claude-opus-5-5` | Claude model used for checks and explanations. `claude-sonnet-5-5` and `claude-haiku-5-5` cost less |
| `SAKUBUN_EFFORT` | `medium` | How much the model thinks: `low`, `medium` or `high` |
| `SAKUBUN_HOST` | `127.0.0.1` | Address the server listens on |
| `SAKUBUN_PORT` | `8000` | Port |
| `SAKUBUN_GAME` | off | Set to `1` to enable Play mode |
| `SAKUBUN_GAME_HOTKEY` | `ctrl+shift+j` | Starting capture hotkey (the one saved in capture setup takes over) |

AI requests only happen when you press a button (check, "what does this say", explain or check a guess, "ask Claude which structure…"). Each one is a single API call of a few thousand tokens at most.

## Development

Run the backend and the Vite dev server side by side; the dev server forwards `/api` to the backend and reloads the page as you edit.

```bash
cd backend && python -m app
```

```bash
cd frontend && npm run dev
```

Backend tests (they replace Claude with canned answers, so no key is needed):

```bash
cd backend && pip install -r requirements-dev.txt && pytest
```

## Layout

| Path | What it is |
|---|---|
| `backend/app/main.py` | FastAPI routes; also serves `frontend/dist` |
| `backend/app/analyzer.py` | Tokenizing (Janome), furigana alignment, conjugation chains |
| `backend/app/dictionary.py` | Builds and searches the SQLite dictionary |
| `backend/app/grammar.py` | Grammar search, lookup and pattern spotting |
| `backend/app/ai.py` | Prompts and Claude API calls |
| `backend/app/game/` | Play mode: screenshots, text-box reshaping and OCR, hotkey, clipboard, auto-watch and the live feed |
| `backend/data/` | JMdict (four JSON files), KANJIDIC2 subset, grammar reference |
| `frontend/src/App.jsx` | Page shell: the two views and the look-up drawer |
| `frontend/src/views/` | Write, Read and Play views; Dictionary and Grammar panes shown in the drawer |
| `frontend/src/components/Sentence.jsx` | One analyzed sentence (words, patterns, guess-first), shared by Read and Play |
| `frontend/src/components/Japanese.jsx` | Furigana rendering and shared pieces |
| `frontend/src/settings.jsx` | Furigana and display preferences |

The first version of this app was a single static page published as a Claude artifact. It is in the git history (first commit on `main`).

## Caveats

- The Genki and Tobira grammar lists were compiled from memory and learner-made lists, not checked against the books. Some Tobira items may be missing or in the wrong chapter. Explanations and example sentences are original.
- Furigana comes from a tokenizer and is sometimes wrong for ambiguous readings.
- AI checks and explanations can be wrong.
- The real Claude API call has not been exercised in automated tests; they use canned answers.
- Play mode's Windows parts (global hotkey, real screen capture, the Windows clipboard) have only been tested with stand-ins, not on a real Windows PC. The OCR model was run for real, but on rendered test images with a plain font, not on real game screens; stylized fonts and text over busy scenery will read less reliably.

## Data and licenses

- Dictionary: [JMdict](https://www.edrdg.org/jmdict/j_jmdict.html) and [KANJIDIC2](https://www.edrdg.org/wiki/index.php/KANJIDIC_Project), © Electronic Dictionary Research and Development Group, CC BY-SA 4.0. The files in `backend/data/` derived from them are under the same license.
- [Janome](https://github.com/mocobeta/janome) (Apache-2.0) with the IPA dictionary.
- [manga-ocr](https://github.com/kha-white/manga-ocr) (Apache-2.0), [mss](https://github.com/BoboTiG/python-mss) (MIT), Pillow, pyperclip: Play mode only.
- [WanaKana](https://github.com/WaniKani/WanaKana) (MIT) and [wanakana-python](https://github.com/starwort/wanakana) (MPL-2.0).
