#!/usr/bin/env bash
# Installs Tunnel Manager for the current user.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/wg_menu"
BIN_DIR="$HOME/.local/bin"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/wg_menu"
APPS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"

install -Dm755 "$SRC/wg_menu_gui.py" "$BIN_DIR/wg_menu_gui.py"
echo "Installed $BIN_DIR/wg_menu_gui.py"

if [[ -e "$CONFIG_DIR/config.json" ]]; then
    echo "Config already exists, left untouched: $CONFIG_DIR/config.json"
else
    install -Dm644 "$SRC/config.example.json" "$CONFIG_DIR/config.json"
    echo "Created example config: $CONFIG_DIR/config.json"
fi

mkdir -p "$APPS_DIR"
sed "s|^Exec=.*|Exec=$BIN_DIR/wg_menu_gui.py|" "$SRC/wg_menu.desktop" > "$APPS_DIR/wg_menu.desktop"
chmod 644 "$APPS_DIR/wg_menu.desktop"
echo "Installed $APPS_DIR/wg_menu.desktop"

command -v update-desktop-database >/dev/null && update-desktop-database "$APPS_DIR" || true

case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) echo "Warning: $BIN_DIR is not in your PATH." ;;
esac
