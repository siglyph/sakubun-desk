#!/usr/bin/env bash
# Mac and Linux starter for Sakubun Desk: makes sure Python 3.10+ is installed (offering to install
# it on a Mac with Homebrew), then hands over to launcher.py, which sets up and starts everything else.
# Run by "Start Sakubun Desk.command" and "Update Sakubun Desk.command".
cd "$(dirname "$0")/.." || exit 1
mode="${1:-start}"

# A double-clicked script may not see the PATH a terminal would, so also look in the usual places.
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin"

find_python() {
  for c in python3.13 python3.12 python3.11 python3.10 python3 python; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
      command -v "$c"
      return 0
    fi
  done
  for c in /Library/Frameworks/Python.framework/Versions/3.1[0-9]/bin/python3; do
    if [ -x "$c" ] && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
      echo "$c"
      return 0
    fi
  done
  return 1
}

stop() {
  echo
  echo "Problem: $1"
  read -r -p "Press Enter to close this window. " _
  exit 1
}

PY="$(find_python)"
if [ -z "$PY" ]; then
  echo
  echo "Sakubun Desk needs Python (version 3.10 or newer), and it isn't installed."
  if [ "$(uname)" = "Darwin" ]; then
    if command -v brew >/dev/null 2>&1; then
      read -r -p "Install Python 3.12 with Homebrew now? [Y/n] " answer
      case "$answer" in [nN]*) ;; *) brew install python@3.12 ;; esac
    else
      echo "Opening the Python download page. Install Python, then start Sakubun Desk again."
      open "https://www.python.org/downloads/macos/"
    fi
  else
    echo "Install it with your package manager, for example:"
    echo "  sudo apt install python3 python3-venv     (Debian, Ubuntu, Mint)"
    echo "  sudo dnf install python3                  (Fedora)"
  fi
  PY="$(find_python)" || stop "Python still isn't available. Install it, then start Sakubun Desk again."
fi

if [ "$mode" = "update" ]; then
  exec "$PY" scripts/launcher.py --update
fi
exec "$PY" scripts/launcher.py
