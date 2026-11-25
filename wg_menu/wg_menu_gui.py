#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Qt (PyQt6) front-end to start/stop WireGuard (wg-quick) and other tunnels.

Profiles are read from $XDG_CONFIG_HOME/wg_menu/config.json (normally
~/.config/wg_menu/config.json); if it does not exist, from ./config.json or
./config.example.json in the current directory. Changes are always saved to
the user config file.
"""

import json
import os
import shlex
import shutil
import sys
import tempfile
from pathlib import Path

from PyQt6.QtCore import QProcess, QTimer, Qt
from PyQt6.QtGui import QAction, QBrush, QColor, QKeySequence
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPlainTextEdit, QPushButton, QSplitter, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

APP_NAME = "wg_menu"
KIND_WG = "wireguard"
KIND_CMD = "command"
KIND_LABELS = {KIND_WG: "WireGuard (wg-quick)", KIND_CMD: "Custom command"}

TERMINAL_CANDIDATES = [
    "konsole -e", "gnome-terminal --", "xfce4-terminal -x", "alacritty -e",
    "kitty", "x-terminal-emulator -e", "xterm -e",
]

DEFAULT_CONFIG = {
    "settings": {
        # Used for non-interactive root commands (GUI password prompt).
        "privilege_command": "pkexec",
        # Empty = auto-detect.
        "terminal_command": "",
    },
    "profiles": [
        {"name": "Full tunnel", "group": "Work", "kind": KIND_WG, "interface": "wg-work"},
        {"name": "Split tunnel", "group": "Work", "kind": KIND_WG, "interface": "wg-work-split"},
        {"name": "Home", "group": "Personal", "kind": KIND_WG, "interface": "wg-home",
         "post_stop": "ip link del wg-home"},
        {"name": "OpenVPN", "group": "Other", "kind": KIND_CMD,
         "start_command": "sudo openvpn --config ~/vpn/client.ovpn",
         "stop_command": "sudo pkill -x openvpn",
         "status_command": "pgrep -x openvpn", "in_terminal": True},
    ],
}


# ----------------------------------------------------------------- config --
def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / APP_NAME / "config.json"


def config_sources() -> list:
    """Read order: user config dir first, then the current working directory."""
    cwd = Path.cwd()
    return [config_path(), cwd / "config.json", cwd / "config.example.json"]


def find_config():
    return next((p for p in config_sources() if p.is_file()), None)


def load_config():
    """Return (config, source_path). source_path is None when using built-in defaults.

    Nothing is written here; the user config is created on the first save.
    """
    source = find_config()
    if source is None:
        data = json.loads(json.dumps(DEFAULT_CONFIG))
    else:
        data = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"{source}: config root must be an object")
    if not isinstance(data.get("settings"), dict):
        data["settings"] = {}
    if not isinstance(data.get("profiles"), list):
        data["profiles"] = []
    for k, v in DEFAULT_CONFIG["settings"].items():
        data["settings"].setdefault(k, v)
    return data, source


def save_config(data: dict) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".config-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


# --------------------------------------------------------------- commands --
def wg_unit(profile: dict) -> str:
    return "wg-quick@" + profile.get("interface", "")


def root_wrap(settings: dict, script: str) -> str:
    priv = settings.get("privilege_command", "").strip()
    inner = f"sh -c {shlex.quote(script)}"
    return f"{priv} {inner}" if priv else inner


def build_command(settings: dict, profile: dict, action: str):
    """Return (shell_command, in_terminal) or None when not applicable."""
    if profile.get("kind") == KIND_WG:
        unit = shlex.quote(wg_unit(profile))
        if action == "start":
            return root_wrap(settings, f"systemctl start {unit}"), False
        if action == "stop":
            script = f"systemctl stop {unit}"
            if profile.get("post_stop"):
                script += f" && {profile['post_stop']}"
            return root_wrap(settings, script), False
        if action == "details":
            return f"watch -n 2 systemctl status {unit}", True
        return None
    cmd = profile.get(f"{action}_command", "").strip() if action != "details" else \
        profile.get("status_command", "").strip()
    if not cmd:
        return None
    return cmd, bool(profile.get("in_terminal")) or action == "details"


def find_terminal(settings: dict):
    custom = settings.get("terminal_command", "").strip()
    if custom:
        parts = shlex.split(custom)
        return parts if parts and shutil.which(parts[0]) else None
    for cand in TERMINAL_CANDIDATES:
        parts = shlex.split(cand)
        if shutil.which(parts[0]):
            return parts
    return None


def is_interface_up(name: str) -> bool:
    return bool(name) and os.path.exists(f"/sys/class/net/{name}")


# ----------------------------------------------------------------- dialogs --
class ProfileDialog(QDialog):
    def __init__(self, parent, profile: dict, groups: list):
        super().__init__(parent)
        self.setWindowTitle("Profile")
        self.setMinimumWidth(480)

        self.name = QLineEdit(profile.get("name", ""))
        self.group = QComboBox()
        self.group.setEditable(True)
        self.group.addItems(groups)
        self.group.setCurrentText(profile.get("group", ""))
        self.kind = QComboBox()
        for k, label in KIND_LABELS.items():
            self.kind.addItem(label, k)
        self.kind.setCurrentIndex(max(0, self.kind.findData(profile.get("kind", KIND_WG))))

        self.interface = QLineEdit(profile.get("interface", ""))
        self.interface.setPlaceholderText("wg-quick config name, e.g. wg0 (/etc/wireguard/wg0.conf)")
        self.post_stop = QLineEdit(profile.get("post_stop", ""))
        self.post_stop.setPlaceholderText("optional, run as root after stopping, e.g. ip link del wg0")

        self.start_cmd = QLineEdit(profile.get("start_command", ""))
        self.stop_cmd = QLineEdit(profile.get("stop_command", ""))
        self.status_cmd = QLineEdit(profile.get("status_command", ""))
        self.status_cmd.setPlaceholderText("optional, exit code 0 = active (e.g. pgrep -x openvpn)")
        self.in_terminal = QCheckBox("Run in a terminal window (interactive: sudo, 2FA, ...)")
        self.in_terminal.setChecked(bool(profile.get("in_terminal")))

        self.form = QFormLayout()
        self.form.addRow("Name", self.name)
        self.form.addRow("Group", self.group)
        self.form.addRow("Type", self.kind)
        self.form.addRow("Interface", self.interface)
        self.form.addRow("Post-stop command", self.post_stop)
        self.form.addRow("Start command", self.start_cmd)
        self.form.addRow("Stop command", self.stop_cmd)
        self.form.addRow("Status command", self.status_cmd)
        self.form.addRow("", self.in_terminal)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(self.form)
        lay.addWidget(buttons)

        self.kind.currentIndexChanged.connect(self._update_rows)
        self._update_rows()

    def _update_rows(self):
        wg = self.kind.currentData() == KIND_WG
        for widget in (self.interface, self.post_stop):
            self.form.setRowVisible(widget, wg)
        for widget in (self.start_cmd, self.stop_cmd, self.status_cmd, self.in_terminal):
            self.form.setRowVisible(widget, not wg)
        self.adjustSize()

    def _accept(self):
        if not self.name.text().strip():
            QMessageBox.warning(self, "Profile", "Name is required.")
            return
        if self.kind.currentData() == KIND_WG:
            iface = self.interface.text().strip()
            if not iface or any(c in iface for c in "/ \t"):
                QMessageBox.warning(self, "Profile", "A valid interface name is required.")
                return
        elif not self.start_cmd.text().strip():
            QMessageBox.warning(self, "Profile", "A start command is required.")
            return
        self.accept()

    def result_profile(self) -> dict:
        p = {
            "name": self.name.text().strip(),
            "group": self.group.currentText().strip() or "Default",
            "kind": self.kind.currentData(),
        }
        if p["kind"] == KIND_WG:
            p["interface"] = self.interface.text().strip()
            if self.post_stop.text().strip():
                p["post_stop"] = self.post_stop.text().strip()
        else:
            p["start_command"] = self.start_cmd.text().strip()
            p["stop_command"] = self.stop_cmd.text().strip()
            p["status_command"] = self.status_cmd.text().strip()
            p["in_terminal"] = self.in_terminal.isChecked()
        return p


class SettingsDialog(QDialog):
    def __init__(self, parent, settings: dict):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(480)
        self.priv = QLineEdit(settings.get("privilege_command", ""))
        self.priv.setPlaceholderText("pkexec  (or: sudo -n, doas, empty = none)")
        self.term = QLineEdit(settings.get("terminal_command", ""))
        self.term.setPlaceholderText("empty = auto-detect, e.g. konsole -e")
        form = QFormLayout()
        form.addRow("Privilege command", self.priv)
        form.addRow("Terminal command", self.term)
        note = QLabel("Privilege command is prepended to WireGuard start/stop commands.\n"
                      "'sudo -n' only works if sudo is configured with NOPASSWD.\n"
                      f"Config file: {config_path()}")
        note.setWordWrap(True)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(note)
        lay.addWidget(buttons)

    def values(self) -> dict:
        return {"privilege_command": self.priv.text().strip(),
                "terminal_command": self.term.text().strip()}


# ------------------------------------------------------------- main window --
class MainWindow(QMainWindow):
    PROFILE_ROLE = Qt.ItemDataRole.UserRole

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Tunnel Manager")
        self.resize(780, 560)
        self.procs = set()
        self.status_procs = {}
        self.config, self.config_source = load_config()

        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Profile", "Type", "Status"])
        self.tree.setRootIsDecorated(True)
        self.tree.itemSelectionChanged.connect(self._update_buttons)
        self.tree.itemDoubleClicked.connect(lambda *_: self.toggle())
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)

        self.btn = {}
        bar = QHBoxLayout()
        for key, label, slot in [
            ("start", "Start", lambda: self.run_action("start")),
            ("stop", "Stop", lambda: self.run_action("stop")),
            ("details", "Details", lambda: self.run_action("details")),
            ("add", "Add…", self.add_profile),
            ("edit", "Edit…", self.edit_profile),
            ("delete", "Delete", self.delete_profile),
            ("wg", "wg show", self.wg_show),
            ("settings", "Settings…", self.open_settings),
        ]:
            b = QPushButton(label)
            b.clicked.connect(slot)
            self.btn[key] = b
            bar.addWidget(b)
            if key in ("details", "delete"):
                bar.addSpacing(12)
        bar.addStretch(1)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.tree)
        splitter.addWidget(self.log)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)

        central = QWidget()
        lay = QVBoxLayout(central)
        lay.addLayout(bar)
        lay.addWidget(splitter)
        self.setCentralWidget(central)

        refresh = QAction("Refresh", self)
        refresh.setShortcut(QKeySequence("F5"))
        refresh.triggered.connect(self.refresh_status)
        self.addAction(refresh)

        self.populate()
        if self.config_source is None:
            self.log.appendPlainText(f"No config found, using defaults. Changes will be saved to {config_path()}")
        else:
            self.log.appendPlainText(f"Loaded config: {self.config_source}")
            if self.config_source != config_path():
                self.log.appendPlainText(f"Changes will be saved to {config_path()}")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_status)
        self.timer.start(3000)

    # -- model/view
    def profiles(self) -> list:
        return self.config["profiles"]

    def populate(self, select=None):
        self.tree.blockSignals(True)
        self.tree.clear()
        groups = {}
        for idx, p in enumerate(self.profiles()):
            g = groups.get(p.get("group", "Default"))
            if g is None:
                g = QTreeWidgetItem(self.tree, [p.get("group", "Default")])
                f = g.font(0)
                f.setBold(True)
                g.setFont(0, f)
                g.setFirstColumnSpanned(True)
                g.setExpanded(True)
                groups[p.get("group", "Default")] = g
            it = QTreeWidgetItem(g, [p["name"], KIND_LABELS.get(p.get("kind"), "?"), ""])
            it.setData(0, self.PROFILE_ROLE, idx)
            if select == idx:
                self.tree.setCurrentItem(it)
        self.tree.header().resizeSection(0, 300)
        self.tree.blockSignals(False)
        self._update_buttons()
        self.refresh_status()

    def current_index(self):
        it = self.tree.currentItem()
        if it is None:
            return None
        return it.data(0, self.PROFILE_ROLE)

    def current_profile(self):
        idx = self.current_index()
        return None if idx is None else self.profiles()[idx]

    def _items(self):
        for gi in range(self.tree.topLevelItemCount()):
            g = self.tree.topLevelItem(gi)
            for ci in range(g.childCount()):
                yield g.child(ci)

    def _update_buttons(self):
        p = self.current_profile()
        settings = self.config["settings"]
        for key in ("start", "stop", "details"):
            self.btn[key].setEnabled(p is not None and build_command(settings, p, key) is not None)
        self.btn["edit"].setEnabled(p is not None)
        self.btn["delete"].setEnabled(p is not None)

    # -- status
    def set_status(self, item, active):
        if active is None:
            item.setText(2, "—")
            item.setForeground(2, QBrush())
        elif active:
            item.setText(2, "● active")
            item.setForeground(2, QBrush(QColor("#2e9e47")))
        else:
            item.setText(2, "○ inactive")
            item.setForeground(2, QBrush(QColor("#888888")))

    def refresh_status(self):
        for item in self._items():
            idx = item.data(0, self.PROFILE_ROLE)
            p = self.profiles()[idx]
            if p.get("kind") == KIND_WG:
                self.set_status(item, is_interface_up(p.get("interface", "")))
            elif p.get("status_command"):
                self._check_custom(idx, item, p)
            else:
                self.set_status(item, None)

    def _check_custom(self, idx, item, p):
        if idx in self.status_procs:
            return
        proc = QProcess(self)
        self.status_procs[idx] = proc

        def done(code, _status):
            self.status_procs.pop(idx, None)
            proc.deleteLater()
            for it in self._items():
                if it.data(0, self.PROFILE_ROLE) == idx:
                    self.set_status(it, code == 0)

        proc.finished.connect(done)
        proc.errorOccurred.connect(lambda _e: done(1, None))
        proc.start("/bin/sh", ["-c", p["status_command"]])

    # -- actions
    def toggle(self):
        p = self.current_profile()
        if p is None:
            return
        item = self.tree.currentItem()
        active = item.text(2).startswith("●")
        self.run_action("stop" if active else "start")

    def run_action(self, action):
        p = self.current_profile()
        if p is None:
            return
        built = build_command(self.config["settings"], p, action)
        if built is None:
            return
        cmd, in_terminal = built
        label = f"{p.get('group')} / {p['name']}: {action}"
        if in_terminal:
            term = find_terminal(self.config["settings"])
            if term is None:
                QMessageBox.warning(self, "Terminal", "No terminal emulator found. "
                                    "Set one in Settings (e.g. 'konsole -e').")
                return
            script = f"{cmd}; echo; echo '[Press Enter to close]'; read _"
            self.log.appendPlainText(f"$ {label} (terminal)\n  {cmd}")
            if not QProcess.startDetached(term[0], term[1:] + ["sh", "-c", script]):
                self.log.appendPlainText("  failed to launch terminal")
            QTimer.singleShot(3000, self.refresh_status)
            return
        self._run_captured(label, cmd)

    def _run_captured(self, label, cmd, on_output=None):
        self.log.appendPlainText(f"$ {label}\n  {cmd}")
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.procs.add(proc)
        buf = []

        def read():
            text = bytes(proc.readAllStandardOutput()).decode(errors="replace")
            buf.append(text)
            if on_output is None and text.strip():
                self.log.appendPlainText(text.rstrip())

        def done(code, _status):
            read()
            if on_output is not None:
                on_output("".join(buf), code)
            else:
                self.log.appendPlainText("  → OK" if code == 0 else f"  → exit code {code}")
            self.procs.discard(proc)
            proc.deleteLater()
            self.refresh_status()

        def failed(_err):
            self.log.appendPlainText(f"  → could not run: {proc.errorString()}")

        proc.readyReadStandardOutput.connect(read)
        proc.finished.connect(done)
        proc.errorOccurred.connect(failed)
        proc.start("/bin/sh", ["-c", cmd])

    def wg_show(self):
        cmd = root_wrap(self.config["settings"], "wg show")

        def show(text, code):
            dlg = QDialog(self)
            dlg.setWindowTitle("wg show")
            dlg.resize(640, 420)
            view = QPlainTextEdit(text.strip() or f"(no output, exit code {code})")
            view.setReadOnly(True)
            view.setStyleSheet("font-family: monospace;")
            lay = QVBoxLayout(dlg)
            lay.addWidget(view)
            dlg.show()

        self._run_captured("wg show", cmd, on_output=show)

    # -- profile editing
    def _groups(self):
        seen = []
        for p in self.profiles():
            if p.get("group") not in seen:
                seen.append(p.get("group"))
        return seen

    def _persist(self):
        try:
            save_config(self.config)
        except OSError as e:
            QMessageBox.critical(self, "Config", f"Could not save {config_path()}:\n{e}")

    def add_profile(self):
        cur = self.current_profile()
        base = {"group": cur.get("group", "")} if cur else {}
        dlg = ProfileDialog(self, base, self._groups())
        if dlg.exec():
            self.profiles().append(dlg.result_profile())
            self._persist()
            self.populate(select=len(self.profiles()) - 1)

    def edit_profile(self):
        idx = self.current_index()
        if idx is None:
            return
        dlg = ProfileDialog(self, self.profiles()[idx], self._groups())
        if dlg.exec():
            self.profiles()[idx] = dlg.result_profile()
            self._persist()
            self.populate(select=idx)

    def delete_profile(self):
        idx = self.current_index()
        if idx is None:
            return
        p = self.profiles()[idx]
        if QMessageBox.question(self, "Delete", f"Delete profile '{p['name']}' "
                                f"from group '{p.get('group')}'?") \
                == QMessageBox.StandardButton.Yes:
            del self.profiles()[idx]
            self._persist()
            self.populate()

    def open_settings(self):
        dlg = SettingsDialog(self, self.config["settings"])
        if dlg.exec():
            self.config["settings"].update(dlg.values())
            self._persist()
            self._update_buttons()

    def _context_menu(self, pos):
        if self.current_profile() is None:
            return
        menu = QMenu(self)
        for key, label in [("start", "Start"), ("stop", "Stop"), ("details", "Details")]:
            a = menu.addAction(label)
            a.setEnabled(self.btn[key].isEnabled())
            a.triggered.connect(lambda _=False, k=key: self.run_action(k))
        menu.addSeparator()
        menu.addAction("Edit…", self.edit_profile)
        menu.addAction("Delete", self.delete_profile)
        menu.exec(self.tree.viewport().mapToGlobal(pos))


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName(APP_NAME)
    try:
        win = MainWindow()
    except (ValueError, OSError) as e:
        QMessageBox.critical(None, "Config error", f"Cannot load config:\n{e}")
        return 1
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
