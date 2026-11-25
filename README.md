# Tunnel Manager (wg_menu)

A small Qt (PyQt6) desktop app to start and stop WireGuard (`wg-quick`) and other
VPN/tunnel profiles, and to add, edit and delete those profiles from the UI.

## Features

- Profiles organised in groups, with a live `active` / `inactive` status.
- **WireGuard profiles:** just give the `wg-quick` config name; the app runs
  `systemctl start|stop wg-quick@<interface>`. An optional post-stop command
  (e.g. `ip link del wg0`) is supported, and *Details* shows `systemctl status`.
- **Custom command profiles:** arbitrary start / stop / status commands, optionally
  run inside a terminal window (interactive `sudo`, 2FA prompts, ...).
- `wg show` button, command log, context menu, double-click to toggle, `F5` to refresh.
- Profiles are added/edited/removed from the UI and saved automatically.

## Requirements

- Python 3.9+ and [PyQt6](https://pypi.org/project/PyQt6/)
- `wg-quick` and systemd for WireGuard profiles
- A privilege helper for root commands: `pkexec` (default, graphical prompt), or
  `sudo -n` with NOPASSWD
- A terminal emulator for interactive profiles (auto-detected: konsole,
  gnome-terminal, xfce4-terminal, alacritty, kitty, xterm, ...)

```sh
pip install PyQt6      # or your distribution's python-pyqt6 package
```

## Usage

```sh
python3 wg_menu/wg_menu_gui.py
```

To install it as a launcher, put the script somewhere in your `PATH`
(e.g. `~/.local/bin`) and install the desktop entry:

```sh
install -Dm755 wg_menu/wg_menu_gui.py ~/.local/bin/wg_menu_gui.py
install -Dm644 wg_menu/wg_menu.desktop ~/.local/share/applications/wg_menu.desktop
```

## Configuration

The config is looked up in this order, and the first file found is used:

1. `$XDG_CONFIG_HOME/wg_menu/config.json` (normally `~/.config/wg_menu/config.json`)
2. `./config.json` in the current working directory
3. `./config.example.json` in the current working directory
4. Built-in defaults

Changes made in the UI are always saved to (1); files in the working directory are
never modified. To get started, copy the example:

```sh
mkdir -p ~/.config/wg_menu
cp wg_menu/config.example.json ~/.config/wg_menu/config.json
```

### Format

```json
{
  "settings": {
    "privilege_command": "pkexec",
    "terminal_command": ""
  },
  "profiles": [
    {"name": "Full tunnel", "group": "Work", "kind": "wireguard", "interface": "wg-work"},
    {"name": "Home", "group": "Personal", "kind": "wireguard", "interface": "wg-home",
     "post_stop": "ip link del wg-home"},
    {"name": "OpenVPN", "group": "Other", "kind": "command",
     "start_command": "sudo openvpn --config ~/vpn/client.ovpn",
     "stop_command": "sudo pkill -x openvpn",
     "status_command": "pgrep -x openvpn",
     "in_terminal": true}
  ]
}
```

| Setting | Meaning |
|---|---|
| `privilege_command` | Prefix for root WireGuard commands (`pkexec`, `sudo -n`, `doas`, or empty). |
| `terminal_command` | Terminal launcher, e.g. `konsole -e`. Empty = auto-detect. |

| Profile key | Applies to | Meaning |
|---|---|---|
| `name`, `group` | all | Label and group shown in the tree. |
| `kind` | all | `wireguard` or `command`. |
| `interface` | wireguard | `wg-quick` config name (`/etc/wireguard/<interface>.conf`). |
| `post_stop` | wireguard | Optional root command run after stopping. |
| `start_command`, `stop_command` | command | Shell commands (stop is optional). |
| `status_command` | command | Optional; exit code 0 means active. |
| `in_terminal` | command | Run in a terminal window. |

## License

GPL-3.0-or-later. See [LICENSE](LICENSE). PyQt6 is itself licensed under the GPLv3
(or a commercial license).
