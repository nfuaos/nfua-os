"""'Connect your Steam library': the optional full owned list through Steam's Web API with the
user's own key. Plain steps, the key field hides what is typed, the key goes to the keyring and is
never shown again; network work runs off the GUI thread."""
import threading

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout)

from nfua_common import config, fmt

from .. import launch, store, webapi

STEPS = ("Steam shows which games you own to programs that use your own Steam Web API key.\n\n"
         "1. Open Steam's key page and sign in.\n"
         "2. Type any name for the domain (for example: localhost), agree, and copy the key.\n"
         "3. Paste it below and press “Save and load my games”.\n\n"
         "The key is kept in your keyring, is never shown again and is only sent to Steam. "
         "“Forget the key” removes it.")


class Bridge(QObject):
    done = pyqtSignal(dict)


class ConnectDialog(QDialog):
    def __init__(self, lk, parent=None, on_done=None, on_covers=None):
        super().__init__(parent)
        self.lk = lk
        self.on_done = on_done
        self.on_covers = on_covers
        self.sync = False
        px = lk.px
        self.setWindowTitle("Connect your Steam library")
        self.setMinimumWidth(px(560))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(20), px(18), px(20), px(18))
        lay.setSpacing(px(10))
        title = QLabel("CONNECT YOUR STEAM LIBRARY")
        title.setFont(lk.heading(14, 2))
        lay.addWidget(title)
        text = QLabel(STEPS)
        text.setWordWrap(True)
        lay.addWidget(text)
        self.page_btn = QPushButton("&Open Steam's key page")
        self.page_btn.clicked.connect(self.open_page)
        lay.addWidget(self.page_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("Steam Web API key")
        lay.addWidget(self.key)
        self.covers = QCheckBox("Also &download covers of games that are not installed (from Steam's picture server)")
        self.covers.setChecked(bool(store.settings()["online_covers"]))
        self.covers.toggled.connect(self._covers)
        lay.addWidget(self.covers)
        self.status = QLabel("")
        self.status.setObjectName("dim")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        row = QHBoxLayout()
        self.save_btn = QPushButton("&Save and load my games")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self.save)
        self.refresh_btn = QPushButton("&Load again")
        self.refresh_btn.clicked.connect(lambda: self._run("refresh"))
        self.forget_btn = QPushButton("&Forget the key")
        self.forget_btn.clicked.connect(lambda: self._run("forget"))
        close = QPushButton("&Close")
        close.clicked.connect(self.accept)
        for b in (self.save_btn, self.refresh_btn, self.forget_btn):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self.bridge = Bridge(self)
        self.bridge.done.connect(self._done)
        self.show_state()

    def _covers(self, on):
        config.merge_write(store.settings_path(), {"online_covers": bool(on)})
        if on and self.on_covers and store.settings()["steam_online"]:
            self.on_covers(True)

    def show_state(self):
        c = webapi.cached_owned() or {}
        on = bool(store.settings()["steam_online"])
        if launch.gate():
            self.status.setText(launch.gate())
        elif on and c:
            self.status.setText("Connected ✓  %d games owned · loaded %s" % (
                len(c.get("games") or []), fmt.datetime(c.get("fetched") or 0)))
        else:
            self.status.setText("Not connected.")
        self.refresh_btn.setVisible(on)
        self.forget_btn.setVisible(on)

    def open_page(self):
        why = launch.gate()
        if why:
            self.status.setText(why)
            return
        argv = ["xdg-open", webapi.KEY_PAGE]
        why = launch.fenced(argv)
        if why:
            self.status.setText(why)
            return
        from nfua_common import paths, restart, scale
        import os
        restart.start_detached(argv, dict(os.environ) if paths.in_test() else scale.child_env())
        self.status.setText("Steam's key page opens in your browser.")

    def save(self):
        key = self.key.text().strip()
        self.key.clear()                        # never kept in the field
        if not key:
            self.status.setText("Paste the key first.")
            return
        self._run("save", key)

    def _run(self, what, key=None):
        why = launch.gate()
        if why:
            self.status.setText(why)
            return
        self.status.setText({"save": "Saving the key and loading your games ...", "refresh": "Loading your games ...",
                             "forget": "Forgetting the key ..."}[what])
        for b in (self.save_btn, self.refresh_btn, self.forget_btn):
            b.setEnabled(False)

        def job(key=key):
            try:
                if what == "save":
                    webapi.save_key(key)
                    config.merge_write(store.settings_path(), {"steam_online": True})
                    res = webapi.refresh(force=True)
                    out = {"ok": "Connected ✓  %d games owned." % len(res["games"]), "loaded": len(res["games"])}
                elif what == "refresh":
                    res = webapi.refresh(force=True)
                    out = {"ok": "Loaded: %d games owned." % len(res["games"]), "loaded": len(res["games"])}
                else:
                    webapi.forget_key()
                    config.merge_write(store.settings_path(), {"steam_online": False})
                    out = {"ok": "The key is forgotten."}
            except (webapi.Error, launch.Refused) as e:
                out = {"error": str(e)}
            del key
            self.bridge.done.emit(out)

        if self.sync:
            job()
        else:
            threading.Thread(target=job, daemon=True, name="nfua-games-webapi").start()

    def _done(self, out):
        for b in (self.save_btn, self.refresh_btn, self.forget_btn):
            b.setEnabled(True)
        self.show_state()
        self.status.setText(out.get("ok") or out.get("error") or "")
        if self.on_done:
            self.on_done(out)
