#!/usr/bin/env bash
# One-shot setup on a Mac: builds open_oura's ring client and installs ring-libre.
# Safe to re-run. It never talks to the ring and never resets anything.
set -euo pipefail

OPEN_OURA_REPO="https://github.com/Th0rgal/open_oura"
OPEN_OURA_COMMIT="ef5d6c3ac1b22e320a096dcfe4480fc10907ef6f"   # tested against this schema
HOME_DIR="${RING_LIBRE_HOME:-$HOME/.ring-libre}"
SRC="$HOME_DIR/open_oura"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"

say() { printf '\n==> %s\n' "$*"; }

command -v git >/dev/null || { echo "git is missing. Run: xcode-select --install"; exit 1; }
if ! command -v cargo >/dev/null; then
  say "Installing Rust (rustup)"
  curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
  # shellcheck disable=SC1091
  source "$HOME/.cargo/env"
fi
PY="$(command -v python3.13 || command -v python3.12 || command -v python3.11 || command -v python3 || true)"
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
  || { echo "Need Python 3.11 or newer. Try: brew install python@3.13"; exit 1; }

mkdir -p "$HOME_DIR" && chmod 700 "$HOME_DIR"

say "Fetching open_oura at ${OPEN_OURA_COMMIT:0:7}"
if [ ! -d "$SRC/.git" ]; then
  git clone --quiet "$OPEN_OURA_REPO" "$SRC"
fi
git -C "$SRC" fetch --quiet origin
git -C "$SRC" checkout --quiet "$OPEN_OURA_COMMIT"

say "Building the ring client (first build takes a few minutes)"
cargo build --release --quiet --manifest-path "$SRC/Cargo.toml" -p oura-cli
OURA_BIN="$SRC/target/release/oura"

say "Installing ring-libre"
"$PY" -m venv "$HOME_DIR/venv"
"$HOME_DIR/venv/bin/pip" install --quiet --upgrade pip
"$HOME_DIR/venv/bin/pip" install --quiet "$REPO_ROOT"
mkdir -p "$HOME/.local/bin"
ln -sf "$HOME_DIR/venv/bin/ringlibre" "$HOME/.local/bin/ringlibre"

TZ_NAME="$(readlink /etc/localtime 2>/dev/null | sed 's#.*/zoneinfo/##' || true)"
"$HOME/.local/bin/ringlibre" init --oura-bin "$OURA_BIN" --web-dir "$REPO_ROOT/web" ${TZ_NAME:+--tz "$TZ_NAME"}

say "Done"
cat <<EOF
ringlibre is at ~/.local/bin/ringlibre (add ~/.local/bin to PATH if needed).
Ring client: $OURA_BIN

Next: read "Getting your ring key" in the README before you touch the ring.
Give your terminal Bluetooth access in System Settings > Privacy & Security > Bluetooth.
EOF
