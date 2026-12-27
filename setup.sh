#!/usr/bin/env bash
# One-step setup for macOS / Linux: Python deps + official Luau CLI.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
QA="$ROOT/roblox-qa"
TOOLS="$QA/.tools"
BIN="$TOOLS/bin"
LUAU_VERSION="${LUAU_VERSION:-0.751}"

echo "== roblox-qa setup =="

if command -v python3 >/dev/null 2>&1; then
  PY=python3
elif command -v python >/dev/null 2>&1; then
  PY=python
else
  echo "Python 3 is required. Install it from https://www.python.org/downloads/ and re-run setup."
  exit 1
fi

echo "Using $($PY --version)"
if "$PY" -m venv "$QA/.venv" 2>/dev/null; then
  # shellcheck disable=SC1091
  source "$QA/.venv/bin/activate"
  python -m pip install --upgrade pip
  python -m pip install -r "$QA/requirements.txt"
else
  echo "venv is not available; installing Pillow for the current user instead."
  rm -rf "$QA/.venv"
  "$PY" -m pip install --user -r "$QA/requirements.txt"
fi

mkdir -p "$BIN" "$TOOLS/download"
OS="$(uname -s)"
ARCH="$(uname -m)"
case "$OS" in
  Linux)  ZIP="luau-ubuntu.zip" ;;
  Darwin) ZIP="luau-macos.zip" ;;
  *) echo "Unsupported OS: $OS"; exit 1 ;;
esac

URL="https://github.com/luau-lang/luau/releases/download/${LUAU_VERSION}/${ZIP}"
echo "Downloading Luau ${LUAU_VERSION} from official GitHub releases..."
echo "  $URL"
if command -v curl >/dev/null 2>&1; then
  curl -fsSL "$URL" -o "$TOOLS/download/$ZIP"
elif command -v wget >/dev/null 2>&1; then
  wget -q "$URL" -O "$TOOLS/download/$ZIP"
else
  echo "Need curl or wget to download Luau."
  exit 1
fi

rm -rf "$TOOLS/download/unpacked"
mkdir -p "$TOOLS/download/unpacked"
unzip -o "$TOOLS/download/$ZIP" -d "$TOOLS/download/unpacked" >/dev/null

# Official zips contain luau, luau-compile, luau-analyze (sometimes in a subfolder).
find "$TOOLS/download/unpacked" -type f \( -name luau -o -name luau-compile -o -name luau-analyze -o -name luau-ast \) -exec cp {} "$BIN/" \;
chmod +x "$BIN"/luau* 2>/dev/null || true

if [ ! -x "$BIN/luau" ]; then
  echo "Download finished but the luau binary was not found in the zip."
  echo "Contents:"
  find "$TOOLS/download/unpacked" -type f | head
  exit 1
fi

echo
echo "Luau: $($BIN/luau --help 2>&1 | head -n 1 || true)"
echo "Setup complete."
echo
echo "Try:"
echo "  ./bin/roblox-qa check sample"
echo "  ./start-gui.sh"
echo
echo "Optional tools (auto-detected, skipped if missing): selene, luau-lsp, ffmpeg, rojo"
