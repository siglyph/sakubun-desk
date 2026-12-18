# Sakubun Desk (作文)

A self-hosted web app for practicing Japanese writing and taking apart sentences from Japanese sources. React frontend, Python (FastAPI) backend.

- **Write (書く)**: one text box. Type Japanese, then "Read back" to see the same box with furigana, or "Check" when you're done. Problems are underlined with an explanation and a hint; the corrected version stays hidden until you ask for it. "What does this say?" translates what you actually wrote. No autocomplete and no suggestions while typing.
- **Read (読む)**: paste Japanese text to get a per-sentence breakdown: words coloured by part of speech, plus the grammar patterns spotted in each sentence. English can be hidden, shown, or held back until you've had a go: in "Guess first" mode you write what you think a sentence means, and the AI tells you what you got right and what you misread before showing the translation.
- **Play (遊ぶ)**: read the Japanese in a game as you play. The server screenshots the game's text box and reads it with a local OCR model when you press a hotkey, tap Capture, or let it watch for changes; lines copied by a text hooker (Textractor and similar) come in through the clipboard. For games with text anywhere on the screen, Scene mode captures the whole screen and boxes every piece of text, and on a Windows gaming PC it can freeze the game's screen so you can point at the text, or the live overlay shows what any text means as you rest the mouse on it. Every device with the app open, a second monitor or your phone, shows each line as it arrives, with the same furigana, look-up and guess-first tools. Off by default; see "Play mode" below.
- **Look up (辞書 / 文法)**: tap any word, or press "Look up", and a drawer slides in with the dictionary (about 191,000 JMdict entries, searchable by Japanese, kana, rōmaji or English) and the grammar reference (470 entries following Genki I, Genki II and Tobira, searchable by pattern, rōmaji or English idea such as "or", "have to", "even if"). Furigana and display settings are in the same drawer.

Furigana, the dictionary, the grammar reference and the word-by-word breakdown run entirely on your machine. The writing check, translation, sentence explanations and guess grading are done by an AI. By default that is Claude, through the Claude Code command-line tool signed in with your own Claude account, so it uses your Claude plan and needs no API key. See "AI features" below.

## Quick start (no terminal needed)

1. On the GitHub page, click **Code**, then **Download ZIP**. Unzip it somewhere you'll keep it, such as Documents.
2. Open the unzipped folder and double-click **Start Sakubun Desk** (`Start Sakubun Desk.bat` on Windows, `Start Sakubun Desk.command` on a Mac).
3. Answer the few questions it asks. It installs what's missing, then opens Sakubun Desk in your browser.

The first run takes a few minutes. After that it starts in seconds. Keep the window it opens while you use the app; closing it stops Sakubun Desk.

What the first run does, asking before each install:

- Installs Python if the computer doesn't have it (on Windows with the built-in installer, `winget`; on a Mac with Homebrew, or it opens python.org).
- Installs the app's Python packages into a private folder inside the app (`backend/.venv`), so nothing else on the computer is touched.
- Installs Claude Code with Anthropic's official installer and opens the Claude sign-in page, for the AI features.
- Offers Play mode (reading games; an extra download of several GB) and a desktop shortcut.

To get a newer version later, double-click **Update Sakubun Desk**. It keeps your settings, and on the next start it asks again about anything you skipped, such as Claude Code. To answer the setup questions again, run the launcher with `--setup` (see "Setup" below).

The first time, the computer may be cautious about the downloaded files:

- **Windows** may show "Windows protected your PC". Click **More info**, then **Run anyway**.
- **Mac** may say the file can't be opened. Right-click it, choose **Open**, then **Open** again.
- **Linux**: run `bash "Start Sakubun Desk.command"` in the folder, or use the desktop shortcut it creates.

## Requirements

- Python 3.10 or newer
- Node.js 18 or newer (only to build the frontend)
- [Claude Code](https://code.claude.com/docs/en/setup), signed in with your Claude account (only for the AI features)

## Setup

The double-click files above do all of this. To do it by hand instead, or to re-run setup with options:

```bash
python3 scripts/launcher.py --setup
```

The launcher also takes `--update` (get the newest version) and `--no-start` (set up without starting).

Manual steps, from the repository root. The built web page (`frontend/dist`) is committed, so Node.js is only needed to work on the frontend. A GitHub Action rebuilds and commits `frontend/dist` whenever `frontend/src` changes. To build it yourself:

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

Install the backend (Windows PowerShell). These call the programs inside `.venv` directly, so PowerShell's script policy doesn't get in the way; if `npm` above is refused for the same reason, type `npm.cmd` instead:

```powershell
cd backend
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

Copy `.env.example` to `.env` in the repository root. Every setting in it is optional.

## AI features

The AI features run the Claude Code command-line tool (`claude`) on the same PC as the server, one short request per button press. It uses the Claude account you signed in with, so requests count against your Claude plan's usage limits (the same limits as chatting with Claude and using Claude Code), and no API key or API credits are involved.

1. Install Claude Code: https://code.claude.com/docs/en/setup
2. In a terminal, run `claude` once and sign in with your Claude account. Close it again.
3. Start (or restart) Sakubun Desk.

The server finds `claude` on your PATH. If it lives somewhere else, set `SAKUBUN_CLAUDE_PATH` to the full path. If it is missing or not signed in, the AI buttons say so and everything else keeps working.

Each request runs `claude -p` in an empty temporary folder with all of its tools turned off and nothing saved to your Claude Code history, so it can only answer the prompt. If `ANTHROPIC_API_KEY` is set on the PC, the server hides it from the CLI so it never switches to API billing.

This is your own Claude account used for yourself on your own PC. Don't let other people use your copy: Anthropic doesn't allow apps to offer claude.ai sign-in or plan limits to other users.

Other ways to answer the AI requests (`SAKUBUN_AI` in `.env`):

| Value | What answers |
|---|---|
| `claude-cli` (default) | Claude Code with your Claude plan |
| `anthropic-api` | The Claude API, billed to `ANTHROPIC_API_KEY` |

A locally hosted model (Ollama, LM Studio and the like) is planned as a third option; `backend/app/llm.py` is where it plugs in.

## Run

From `backend/`:

```bash
.venv/bin/python -m app
```

On Windows: `.venv\Scripts\python -m app`

Open http://localhost:8000. The first start takes a few extra seconds while it builds the dictionary database (`backend/data/dict.sqlite`, about 50 MB) from the JSON files.

### Reaching it from other devices

By default the server only answers on the computer it runs on. To use it from your phone or another machine on your LAN or tailnet, set `SAKUBUN_HOST=0.0.0.0` in `.env`, restart, and open `http://<that computer's address>:8000`.

There is no login. Anyone who can reach the port can use the app, and every AI request uses your Claude plan, so only expose it on a network you trust (a Tailscale tailnet is a good fit) and never forward the port to the internet.

## Play mode (reading games)

Play mode runs on the PC the game runs on. It is off by default because it takes screenshots of that PC and reads its clipboard, and the app has no login.

**1. Install the extra packages** (in the backend's virtual environment):

```bash
pip install -r requirements-game.txt
```

This pulls in [manga-ocr](https://github.com/kha-white/manga-ocr), which needs PyTorch (a large install, several GB). The CPU is enough: a capture took about half a second on a CPU in testing, so a GPU build of PyTorch is optional. The first capture downloads the model (about 450 MB) from Hugging Face and takes a minute or so; after that it is cached and loads in a few seconds.

**2. Switch it on**: add `SAKUBUN_GAME=1` to `.env` and restart the server.

**3. Set the region**: open the Play tab, press "Set region", and drag a box around where the game shows its text, with as little of the characters and scenery inside it as you can. Press **Test** to see exactly what the reader picks out of the box and what it reads, adjust if needed, then save. Save one region per game. The app finds the lines of text by their contrast (light text with a dark outline or on a dark box, or dark text on a light box), so colourful artwork in the box is mostly ignored; it then trims the empty space, ignores the box's frame and any furigana row, and re-wraps long lines before reading.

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

### Three ways to read a game: Visual novel, Scene and Overlay

The Play tab has a switch at the top.

- **Visual novel** is everything above: the text always appears in the same box, so you mark that box once and each capture reads it as one line.
- **Scene** is for games whose text can be anywhere: menus, signs, item names, quest logs, speech bubbles. A capture takes the whole screen, finds every piece of text on it, and reads each one. The screenshot shows up in the feed (on your phone or second monitor too) with a box around each piece of text; tap a box to see its reading, meanings and grammar. Lines that belong together, like a two-line speech, are joined into one box.
- **Overlay** is for the same games, live: rest the mouse on any text while you play and a card under it says what it means (see "Live overlay" below).

Scene mode is meant for a gaming PC with an NVIDIA graphics card. Finding the text takes about a second on a processor; reading it is several times faster on the graphics card. When the launcher sees an NVIDIA card and the app's PyTorch can't use it, it offers the graphics card build (about 3 GB). To do it by hand, install the build for your CUDA version from [pytorch.org](https://pytorch.org/get-started/locally/) into the backend's virtual environment.

**Capturing a scene**:

- **Hotkey** (default `Ctrl+Shift+K`, changeable under Settings in Scene mode; it must differ from the Visual novel hotkey): press it in the game. Windows only.
- **Capture scene**: the same thing from the app or your phone. It never freezes the screen, since you aren't at the PC.

**Freeze-frame** (Windows, on by default): pressing the hotkey also freezes the screen. A window shows the screenshot exactly over the game, with a box around each piece of text. Point at a box to see what it says, click it to keep it open, and click a word for its dictionary entry or a pattern for its grammar. Press `Esc` or the hotkey again to go back to the game; the scene stays in the feed. If the game runs on a second monitor, choose that monitor under Settings (by default Scene mode uses the Visual novel region's monitor, or the main one).

Things to know:

- Run the game in **borderless windowed** mode, both for the screenshot and so the freeze-frame window can cover it.
- Scenes are kept in memory only (the last 20).
- Tested on one real game screenshot (a menu with 8 text lines over character art): every line was found and no artwork was mistaken for text; 5 of the 7 boxes read exactly, and the two with numbers in brackets in a narrow font came out slightly wrong ("Fix text" corrects them). Vertical text, small HUD numbers and text on very busy backgrounds haven't been tested.

### Live overlay (Windows gaming PC, games without anti-cheat)

The overlay reads the game while you play it. Press `Ctrl+Shift+L` in the game (or "Turn on overlay" in the Play tab's Overlay mode, from any device) and rest the mouse on any Japanese text. After a moment a card appears just under the text with:

- the line with furigana (and, if you switch on "English on card", a translation by Claude, one request per new line);
- each word's meaning from the dictionary, with how it was conjugated (causative, て-form, …);
- the grammar patterns in it.

The game keeps running and gets every click: nothing covers the text, and the card never takes the keyboard. Move the mouse away and the card goes; move onto the card to read a long one. If the text under the card changes (the dialogue moves on), the card follows it. Text you pointed at before is remembered, so pointing at it again is instant. Each line you point at also appears in Overlay mode's feed, on your phone too, with the usual guess-first and look-up tools. Press the hotkey again to turn the overlay off.

How it works: the server follows the mouse pointer, screenshots the area around it when it rests, finds the line under it (and the lines that belong with it) with Scene mode's text finder, and reads it with the same OCR. On a processor a new line took about half a second to find and read in testing, plus the 0.3 second rest; the graphics card build of PyTorch makes the reading part faster.

Things to know:

- **Only for games without anti-cheat.** The overlay only takes screenshots and shows its own window, and never touches the game's process, but some anti-cheat systems flag any window drawn over a game.
- Run the game in **borderless windowed** mode; over exclusive fullscreen the card can make the game minimize.
- The overlay hotkey (changeable under Settings in Overlay mode) must differ from the other two.
- The card and the pointer were only tested with stand-ins here; the real window on Windows, mixed display scaling across monitors and games that hide the mouse pointer are untested.

## Settings

All read from `.env` (see `.env.example`).

| Variable | Default | What it does |
|---|---|---|
| `SAKUBUN_AI` | `claude-cli` | What answers the AI requests: `claude-cli` or `anthropic-api` |
| `SAKUBUN_CLAUDE_PATH` | found on PATH | Full path to the `claude` program, if it isn't on PATH |
| `SAKUBUN_MODEL` | Claude Code's default | Model name or alias, such as `sonnet`, `opus` or `haiku`. Lighter models use less of your plan |
| `SAKUBUN_FALLBACK_MODEL` | `sonnet` | Used automatically when your plan's usage for the main model runs out (comma-separated list; empty to turn off) |
| `SAKUBUN_EFFORT` | `medium` | How much the model thinks: `low`, `medium` or `high` |
| `ANTHROPIC_API_KEY` | none | Only for `SAKUBUN_AI=anthropic-api` |
| `ANTHROPIC_WORKSPACE_ID` | none | Only for `anthropic-api`, when the key is not tied to one workspace |
| `SAKUBUN_HOST` | `127.0.0.1` | Address the server listens on |
| `SAKUBUN_PORT` | `8000` | Port. If another program is using it, the launcher picks the next free one and says so |
| `SAKUBUN_UPDATE_BRANCH` | the downloaded one | Which version "Update Sakubun Desk" downloads when the folder isn't a Git clone (normally `main`) |
| `SAKUBUN_GAME` | off | Set to `1` to enable Play mode |
| `SAKUBUN_GAME_HOTKEY` | `ctrl+shift+j` | Starting capture hotkey (the one saved in capture setup takes over) |
| `SAKUBUN_SCENE_HOTKEY` | `ctrl+shift+k` | Starting Scene mode hotkey (the one saved in Scene settings takes over) |
| `SAKUBUN_OVERLAY_HOTKEY` | `ctrl+shift+l` | Starting overlay on/off hotkey (the one saved in Overlay settings takes over) |

AI requests only happen when you press a button (check, "what does this say", explain or check a guess, "ask Claude which structure…"). Each one is a single request; through Claude Code they took about 5 to 20 seconds in testing.

## Development

Run the backend and the Vite dev server side by side; the dev server forwards `/api` to the backend and reloads the page as you edit.

```bash
cd backend && python -m app
```

```bash
cd frontend && npm run dev
```

Backend tests (they replace the AI with canned answers and a stand-in `claude` program, so nothing is sent anywhere):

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
| `backend/app/ai.py` | The prompts and answer formats for each AI feature |
| `backend/app/llm.py` | Who answers them: Claude Code CLI or the Claude API (and later a local model) |
| `backend/app/game/` | Play mode: screenshots, text-box reshaping and OCR, hotkey, clipboard, auto-watch and the live feed |
| `backend/app/game/scene.py`, `freeze.py` | Scene mode: finding text anywhere on the screen, and the freeze-frame window |
| `backend/app/game/overlay.py`, `overlay_window.py` | The live overlay: following the pointer and reading what's under it, and the card window |
| `backend/data/` | JMdict (four JSON files), KANJIDIC2 subset, grammar reference |
| `frontend/src/App.jsx` | Page shell: the two views and the look-up drawer |
| `frontend/src/views/` | Write, Read and Play views; Dictionary and Grammar panes shown in the drawer |
| `frontend/src/components/Sentence.jsx` | One analyzed sentence (words, patterns, guess-first), shared by Read and Play |
| `frontend/src/components/SceneView.jsx` | A scene's screenshot with its text boxes, shared by the Play feed and the freeze-frame window |
| `frontend/src/components/Japanese.jsx` | Furigana rendering and shared pieces |
| `frontend/src/settings.jsx` | Furigana and display preferences |
| `frontend/dist/` | The built web page (committed; rebuilt by `.github/workflows/build-frontend.yml`) |
| `Start Sakubun Desk.*`, `Update Sakubun Desk.*` | Double-click launchers: `.bat` for Windows, `.command` for Mac and Linux |
| `scripts/bootstrap.ps1`, `scripts/bootstrap.sh` | Make sure Python is installed, then run the launcher |
| `scripts/launcher.py` | Sets everything up, updates, and starts the app (standard library only) |

The first version of this app was a single static page published as a Claude artifact. It is in the git history (first commit on `main`).

## Caveats

- The Genki and Tobira grammar lists were compiled from memory and learner-made lists, not checked against the books. Some Tobira items may be missing or in the wrong chapter. Explanations and example sentences are original.
- Furigana comes from a tokenizer and is sometimes wrong for ambiguous readings.
- AI checks and explanations can be wrong.
- The automated tests use canned AI answers. Each AI feature was also run once for real through Claude Code on Linux; the Windows-specific handling of the `claude` program is only covered by tests.
- Scene mode's freeze-frame window, its hotkey, the live overlay's card window and pointer, and the graphics card speed-up have only been tested with stand-ins, not on a real Windows PC.
- Play mode's Windows parts (global hotkey, real screen capture, the Windows clipboard) were built and tested with stand-ins; Visual novel capture has since been used on a real Windows PC. The OCR model was run for real, but on rendered test images with a plain font, not on real game screens; stylized fonts and text over busy scenery will read less reliably.

## Data and licenses

- Dictionary: [JMdict](https://www.edrdg.org/jmdict/j_jmdict.html) and [KANJIDIC2](https://www.edrdg.org/wiki/index.php/KANJIDIC_Project), © Electronic Dictionary Research and Development Group, CC BY-SA 4.0. The files in `backend/data/` derived from them are under the same license.
- [Janome](https://github.com/mocobeta/janome) (Apache-2.0) with the IPA dictionary.
- [manga-ocr](https://github.com/kha-white/manga-ocr) (Apache-2.0), [mss](https://github.com/BoboTiG/python-mss) (MIT), Pillow, pyperclip: Play mode only.
- [RapidOCR](https://github.com/RapidAI/RapidOCR) (Apache-2.0, with PaddleOCR's text detection model) and [pywebview](https://github.com/r0x0r/pywebview) (BSD-3-Clause): Scene mode only.
- [WanaKana](https://github.com/WaniKani/WanaKana) (MIT) and [wanakana-python](https://github.com/starwort/wanakana) (MPL-2.0).
