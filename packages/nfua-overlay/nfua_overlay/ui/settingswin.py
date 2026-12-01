"""The settings window: a navigation column (like the shell's Settings app) and one page per
topic, written so a new user understands the overlay without reading anything else.

Pages: Getting started · Instant Replay · Recording · Capture · Sound · Hotkeys · Performance
overlay · FPS counter & benchmark · Storage. Every option has a one-line explanation under it and applies at once (the
same path as `--set`: the daemon when it runs, else the file); what only takes effect at the next
capture start says so. Each page has "Reset to defaults" for its own keys."""
import os

from PyQt6.QtCore import QProcess, Qt, QTimer
from PyQt6.QtGui import QIcon, QKeySequence
from PyQt6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout,
                             QKeySequenceEdit, QLabel, QLineEdit, QProgressBar, QPushButton, QRadioButton,
                             QScrollArea, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from nfua_common import fmt

from .. import DISPLAY_NAME, client, gate, gsr, hotkeys, hud, keys, plan, settings, stats, storage
from ..settings import apply_many
from . import icons, look

PAGES = (("start", "Getting started", "overlay.nav.start"), ("replay", "Instant Replay", "overlay.nav.replay"),
         ("recording", "Recording", "overlay.nav.recording"), ("capture", "Capture", "overlay.nav.capture"),
         ("sound", "Sound", "overlay.nav.sound"), ("hotkeys", "Hotkeys", "overlay.nav.hotkeys"),
         ("perf", "Performance overlay", "overlay.nav.perf"), ("fps", "FPS counter and benchmark", "overlay.nav.fps"),
         ("storage", "Storage", "overlay.nav.storage"))
HUD_HOW_TEXT = ("The in-game counter has to be loaded when the game starts; without it the key does nothing in that "
                "game (the overlay then says so in a toast).\n"
                "\u2022 Start the game from the Game Library: it loads the counter (hidden until the key).\n"
                "\u2022 Steam games: use the Game Library's launch option  nfua-games --run %command%  or Game Mode's "
                "line (FPS counter and benchmark page), or put  MANGOHUD=1  before the launch option "
                "(for example  MANGOHUD=1 %command%).\n"
                "\u2022 Other games (scripts, .desktop files): start them with  MANGOHUD=1  in front of the command.\n"
                "\u2022 32-bit games under Wine / Proton: the counter here is 64-bit only, so they need Proton's 64-bit mode "
                "(the Game Library turns it on for you).")
TEXT_COLOURS = (("#f8fafc", "Crisp white"), ("#ffffff", "White"), ("#e6e6e6", "Light grey"),
                ("#ffd75e", "Yellow"), ("#7cff7c", "Green"), ("#6ee7ff", "Cyan"))
LENGTHS = ((30, "30 seconds"), (60, "1 minute"), (120, "2 minutes"), (180, "3 minutes"), (300, "5 minutes"),
           (600, "10 minutes"), (900, "15 minutes"), (1200, "20 minutes"))
QUALITIES = (("low", "Low: 20 Mbit/s, small files"), ("balanced", "Balanced: 35 Mbit/s (recommended)"),
             ("high", "High: 60 Mbit/s, sharpest"), ("custom", "Custom bit rate"))
LATER = ("backend", "replay_seconds", "quality", "bitrate", "fps", "resolution", "codec", "cursor",
         "desktop_audio", "mic", "desktop_source", "mic_source")
SHEET = """
QWidget#settings, QWidget#pagebody, QScrollArea#page { background:%(page_bg)s; border:none; }
QWidget#nav { background:%(nav_bg)s; }
QLabel#apptitle { color:%(text_dim)s; }
QPushButton#navrow { background:transparent; border:none; border-left:%(bar)dpx solid transparent; text-align:left;
    padding:%(rowpad)s; color:%(text)s; }
QPushButton#navrow:hover { background:%(hover)s; }
QPushButton#navrow:checked { border-left:%(bar)dpx solid %(accent)s; }
QLabel#pagetitle, QLabel#section { color:%(text)s; }
QLabel#explain, QLabel#saved { color:%(text_dim)s; }
QLabel#keycap { background:%(cap_bg)s; color:%(text)s; border:%(px1)dpx solid %(cap_border)s; border-radius:%(r)dpx;
    padding:%(cappad)s; }
QFrame#card { background:%(card_bg)s; border:%(px1)dpx solid %(cap_border)s; border-radius:%(r)dpx; }
"""


def combo_to_qt(text):
    t = (text or "").replace("Super+", "Meta+").replace("Prior", "PgUp").replace("Next", "PgDown")
    return QKeySequence.fromString(t, QKeySequence.SequenceFormat.PortableText)


def qt_to_combo(seq):
    t = seq.toString(QKeySequence.SequenceFormat.PortableText).split(",")[0].strip()
    if not t:
        return ""
    t = t.replace("Meta+", "Super+").replace("PgUp", "Prior").replace("PgDown", "Next")
    return keys.normal(t)


def mb_per_minute(mbit):
    return mbit * 60 / 8


def nice(text):
    return text[:1].upper() + text[1:]


class KeyDialog(QDialog):
    """Change one hotkey: press the new key; a key that something else uses is refused with why."""

    def __init__(self, parent, action, current):
        super().__init__(parent)
        self.action = action
        self.setWindowTitle("Change hotkey")
        v = QVBoxLayout(self)
        v.addWidget(QLabel("New key for “%s”: press it now." % settings.HOTKEY_TEXTS[action]))
        self.edit = QKeySequenceEdit(combo_to_qt(current))
        if hasattr(self.edit, "setMaximumSequenceLength"):
            self.edit.setMaximumSequenceLength(1)
        self.edit.keySequenceChanged.connect(self.check)
        v.addWidget(self.edit)
        self.why = QLabel("")
        self.why.setObjectName("warn")
        self.why.setWordWrap(True)
        v.addWidget(self.why)
        bar = QHBoxLayout()
        bar.addStretch(1)
        self.ok = QPushButton("OK")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        bar.addWidget(self.ok)
        bar.addWidget(cancel)
        v.addLayout(bar)
        self.check()

    def value(self):
        try:
            return qt_to_combo(self.edit.keySequence())
        except ValueError:
            return None

    def check(self, *_a):
        v = self.value()
        if v is None:
            why = "Not usable as a hotkey: a letter or digit needs Ctrl, Alt, Shift or Super (games use it)."
        else:
            why = hotkeys.conflict(self.action, v)
        self.why.setText(why)
        self.ok.setEnabled(not why)
        return not why


class SettingsWindow(QWidget):
    def __init__(self, lk, on_close=None, open_panel=None, on_results=None):
        super().__init__(None)
        self.lk, self.on_close, self.open_panel, self.on_results = lk, on_close, open_panel, on_results
        self.setObjectName("settings")
        self.setWindowTitle("%s settings" % DISPLAY_NAME)
        self.readonly = gate.gate()
        px = lk.px
        self.resize(px(1000), px(700))
        self.w = {}                     # key -> widget (filled by bind)
        self.page_keys = {}             # page -> keys its reset sets back
        self.labels = {}                # live texts (the tests read them too)
        self.loading = True             # building the widgets must never write a setting
        self.current = "start"
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        nav = QWidget()
        nav.setObjectName("nav")
        nav.setFixedWidth(px(270))
        nl = QVBoxLayout(nav)
        nl.setContentsMargins(0, px(12), 0, px(12))
        nl.setSpacing(0)
        t = QLabel(DISPLAY_NAME)
        t.setObjectName("apptitle")
        t.setFont(lk.font(12))
        t.setContentsMargins(px(16), 0, 0, px(14))
        nl.addWidget(t)
        self.nav_rows = {}
        self.stack = QStackedWidget()
        for pid, title, slot in PAGES:
            b = QPushButton(title.replace("&", "&&"))
            b.setObjectName("navrow")
            b.setCheckable(True)
            b.setFont(lk.font(13))
            pm = icons.slot_pixmap(slot, px(16))
            if pm is not None and not pm.isNull():
                b.setIcon(QIcon(pm))
                b.setIconSize(pm.size())
            b.clicked.connect(lambda _c=False, p=pid: self.show_page(p))
            nl.addWidget(b)
            self.nav_rows[pid] = b
            sc = QScrollArea()
            sc.setObjectName("page")
            sc.setWidgetResizable(True)
            sc.setFrameShape(QFrame.Shape.NoFrame)
            sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            body = QWidget()
            body.setObjectName("pagebody")
            v = QVBoxLayout(body)
            v.setContentsMargins(px(28), px(18), px(28), px(18))
            v.setSpacing(px(6))
            head = QLabel(title)
            head.setObjectName("pagetitle")
            head.setFont(lk.font(24))
            v.addWidget(head)
            v.addSpacing(px(8))
            self.page_keys[pid] = []
            getattr(self, "page_" + pid)(v, pid)
            v.addStretch(1)
            foot = QHBoxLayout()
            saved = QLabel("")
            saved.setObjectName("saved")
            self.labels["saved_" + pid] = saved
            foot.addWidget(saved, 1)
            if self.page_keys[pid]:
                reset = QPushButton("Reset to defaults")
                reset.setEnabled(not self.readonly)
                reset.clicked.connect(lambda _c=False, p=pid: self.reset(p))
                foot.addWidget(reset)
            v.addLayout(foot)
            sc.setWidget(body)
            self.stack.addWidget(sc)
        nl.addStretch(1)
        if self.readonly:
            ro = QLabel(self.readonly)
            ro.setObjectName("warn")
            ro.setWordWrap(True)
            ro.setContentsMargins(px(16), 0, px(16), 0)
            nl.addWidget(ro)
        root.addWidget(nav)
        root.addWidget(self.stack, 1)
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.refresh_live)
        self.meter_proc = None
        self.meter_peak = 0
        self.loading = False
        self.show_page("start")

    # ------------------------------------------------------------ building blocks
    def sheet(self):
        c = look.C
        light = look.MODE["now"] == "light"
        px = self.lk.px
        d = dict(c, page_bg="#ffffff" if light else "#000000", nav_bg="#f2f2f2" if light else "#1f1f1f",
                 cap_bg="#f3f3f3" if light else "#2b2b2b", cap_border="#c8c8c8" if light else "#4a4a4a",
                 card_bg="#f7f7f7" if light else "#141414", bar=max(3, px(4)), px1=max(1, px(1)), r=px(3),
                 rowpad="%dpx %dpx" % (px(9), px(16)), cappad="%dpx %dpx" % (px(2), px(7)))
        return SHEET % d

    def explain(self, v, text):
        lab = QLabel(text)
        lab.setObjectName("explain")
        lab.setWordWrap(True)
        lab.setFont(self.lk.font(11))
        v.addWidget(lab)
        v.addSpacing(self.lk.px(10))
        return lab

    def section(self, v, text):
        lab = QLabel(text)
        lab.setObjectName("section")
        lab.setFont(self.lk.font(15))
        v.addSpacing(self.lk.px(6))
        v.addWidget(lab)
        return lab

    def caption(self, v, text):
        lab = QLabel(text)
        lab.setFont(self.lk.font(12))
        v.addWidget(lab)
        return lab

    def bind(self, pid, key, widget):
        """Apply `key` at once whenever `widget` changes; Reset on this page sets it back."""
        self.w[key] = widget
        self.page_keys[pid].append(key)
        widget.setEnabled(not self.readonly)

        def changed(*_a):
            if not self.loading:
                self.set_value(key, self.value_of(widget))
        if isinstance(widget, QCheckBox):
            widget.toggled.connect(changed)
        elif isinstance(widget, QComboBox):
            widget.currentIndexChanged.connect(changed)
        elif isinstance(widget, QSpinBox):
            widget.valueChanged.connect(changed)
        elif isinstance(widget, QLineEdit):
            widget.editingFinished.connect(changed)
        return widget

    @staticmethod
    def value_of(widget):
        if isinstance(widget, QCheckBox):
            return widget.isChecked()
        if isinstance(widget, QComboBox):
            return widget.currentData()
        if isinstance(widget, QSpinBox):
            return widget.value()
        if isinstance(widget, QLineEdit):
            return widget.text().strip()
        return None

    def set_value(self, key, val):
        vals = {key: val}
        if key in hud.LOOK_KEYS:                         # a look change makes the preset Custom (same set)
            s = settings.load()
            if s["hud_preset"] != "custom":
                vals = dict(hud.custom_from(s), **{key: val})
        ok, why = apply_many(vals)
        st = client.status()
        msg = why if not ok else ("Saved. It is used from the next time the replay or a recording starts."
                                  if key in LATER and st.get("capturing") else "Saved.")
        self.labels["saved_" + self.current].setText(msg)
        if ok and key.startswith("key_"):
            try:
                stats.write_mango()
            except OSError:
                pass
        if ok and key.startswith("hud_") and self.current == "perf":
            self.labels["saved_perf"].setText(self.hud_saved_text())
        self.update_live()
        return ok

    @staticmethod
    def combo(items):
        c = QComboBox()
        for value, text in items:
            c.addItem(text, value)
        return c

    def keycap_row(self, text):
        row = QHBoxLayout()
        row.setSpacing(self.lk.px(3))
        for i, part in enumerate((text or "none").split("+")):
            if i:
                row.addWidget(QLabel("+"))
            cap = QLabel(part.replace("Prior", "Page Up").replace("Next", "Page Down"))
            cap.setObjectName("keycap")
            cap.setFont(self.lk.font(11))
            row.addWidget(cap)
        row.addStretch(1)
        return row

    # ------------------------------------------------------------ pages
    def page_start(self, v, pid):
        intro = QLabel("NFUA Overlay keeps the last minutes of your game in memory, so you can save a great moment "
                       "after it happened (Instant Replay). It also records on demand, takes screenshots and shows "
                       "an FPS counter. Everything works with hotkeys, also in full-screen games.")
        intro.setWordWrap(True)
        intro.setFont(self.lk.font(12))
        v.addWidget(intro)
        self.section(v, "Your hotkeys")
        self.start_keys = QWidget()
        lay = QVBoxLayout(self.start_keys)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(self.lk.px(4))
        v.addWidget(self.start_keys)
        self.explain(v, "Change them on the Hotkeys page. The screenshot key takes the whole screen into the clips "
                        "folder; Print is still Snip's own key (pick an area, draw on it).")
        self.section(v, "Right now")
        self.labels["state"] = self.caption(v, "")
        self.labels["method"] = self.caption(v, "")
        self.labels["method"].setWordWrap(True)
        row = QHBoxLayout()
        self.try_btn = QPushButton("Try it: turn the instant replay on")
        self.try_btn.setEnabled(not self.readonly)
        self.try_btn.clicked.connect(self.try_it)
        row.addWidget(self.try_btn)
        pb = QPushButton("Open the overlay panel")
        pb.clicked.connect(lambda: self.open_panel and self.open_panel())
        row.addWidget(pb)
        row.addStretch(1)
        v.addLayout(row)
        self.labels["howto"] = self.explain(v, "")

    def page_replay(self, v, pid):
        self.caption(v, "Run the instant replay")
        v.addWidget(self.bind(pid, "replay_mode", self.combo((("game", "Only while a game is running (recommended)"),
                                                               ("always", "Always, also on the desktop")))))
        self.explain(v, "With \u201conly while a game is running\u201d the replay starts when a game window is in front "
                        "and stops (freeing the microphone) when the game quits. Turning the replay on just arms it.")
        self.caption(v, "Microphone in the instant replay")
        v.addWidget(self.bind(pid, "replay_mic", self.combo((("game", "Only while a game is running (recommended)"),
                                                              ("always", "Always"), ("never", "Never")))))
        self.explain(v, "The microphone is never opened on the desktop with nothing to record. Recordings use it "
                        "whenever \u201cRecord the microphone\u201d is on (Sound page). While it is open, the sign in "
                        "the corner says MIC.")
        v.addWidget(self.bind(pid, "replay_at_signin", QCheckBox("Turn the instant replay on when I sign in")))
        self.explain(v, "Then it is always ready (armed until a game starts when it runs only with games).")
        self.caption(v, "Keep the last")
        v.addWidget(self.bind(pid, "replay_seconds", self.combo(LENGTHS)))
        self.labels["ram"] = self.explain(v, "")
        self.caption(v, "Quality")
        v.addWidget(self.bind(pid, "quality", self.combo(QUALITIES)))
        self.explain(v, "The same quality is used for recordings. Length and quality are used from the next time "
                        "the replay starts.")

    def page_recording(self, v, pid):
        self.caption(v, "Save clips and recordings to")
        row = QHBoxLayout()
        self.bind(pid, "folder", QLineEdit())
        self.w["folder"].setPlaceholderText(settings.videos_dir())
        row.addWidget(self.w["folder"], 1)
        pick = QPushButton("Browse…")
        pick.setEnabled(not self.readonly)
        pick.clicked.connect(self.pick_folder)
        row.addWidget(pick)
        v.addLayout(row)
        self.labels["naming"] = self.explain(v, "")
        self.caption(v, "File type")
        v.addWidget(self.bind(pid, "container", self.combo((("mkv", "MKV (recommended: safe if the game crashes)"),
                                                             ("mp4", "MP4 (plays everywhere)")))))
        self.explain(v, "Both keep the desktop sound and the microphone as two separate tracks.")
        self.caption(v, "Quality")
        self.quality2 = self.combo(QUALITIES)
        self.quality2.setEnabled(not self.readonly)
        self.quality2.currentIndexChanged.connect(
            lambda *_a: None if self.loading else (self.set_value("quality", self.quality2.currentData()), self.load()))
        v.addWidget(self.quality2)
        row = QHBoxLayout()
        row.addWidget(QLabel("Custom bit rate:"))
        self.bind(pid, "bitrate", QSpinBox())
        self.w["bitrate"].setRange(5, 200)
        self.w["bitrate"].setSuffix(" Mbit/s")
        row.addWidget(self.w["bitrate"])
        row.addStretch(1)
        v.addLayout(row)
        self.labels["mbmin"] = self.explain(v, "")
        self.caption(v, "Stop recording when the disk has less free space than")
        v.addWidget(self.bind(pid, "min_free_gb", QSpinBox()))
        self.w["min_free_gb"].setRange(0, 1000)
        self.w["min_free_gb"].setSuffix(" GB")
        self.explain(v, "A recording that reaches it is stopped and saved.")

    def page_capture(self, v, pid):
        self.caption(v, "Capture with")
        self.backend_group = QButtonGroup(self)
        have = gsr.binary()
        opts = (("auto", "Automatic (recommended)", "gpu-screen-recorder when it is installed, else the screen grab."),
                ("gsr", "gpu-screen-recorder",
                 "+ works on the graphics card: almost no cost in games.   − records the window in front only "
                 "(this graphics card does not allow recording the whole screen with it)." if have else "Not installed."),
                ("ffmpeg", "Screen grab",
                 "+ the whole screen, every window.   − the processor copies every picture: costs some FPS at 4K."))
        self.backend_buttons = {}
        for value, title, text in opts:
            rb = QRadioButton(title)
            rb.setEnabled(not self.readonly and (value != "gsr" or bool(have)))
            rb.toggled.connect(lambda on, val=value: on and not self.loading and self.set_value("backend", val))
            self.backend_group.addButton(rb)
            self.backend_buttons[value] = rb
            v.addWidget(rb)
            self.explain(v, text)
        self.page_keys[pid].append("backend")
        self.caption(v, "Frames per second")
        v.addWidget(self.bind(pid, "fps", self.combo((("30", "30"), ("60", "60 (recommended)"), ("120", "120")))))
        self.explain(v, "More frames = smoother clips, bigger files.")
        self.caption(v, "Video size")
        v.addWidget(self.bind(pid, "resolution", self.combo((("native", "The screen's own size"), ("2160", "2160p"),
                                                               ("1440", "1440p"), ("1080", "1080p"), ("720", "720p")))))
        self.explain(v, "Smaller sizes make smaller files; the picture is scaled on the graphics card.")
        self.caption(v, "Video codec")
        v.addWidget(self.bind(pid, "codec", self.combo((("hevc", "HEVC / H.265 (recommended)"),
                                                          ("h264", "H.264 (plays everywhere)"),
                                                          ("av1", "AV1 (smallest files, newer players only)")))))
        self.explain(v, "Encoded on the graphics card when it can.")
        v.addWidget(self.bind(pid, "cursor", QCheckBox("Show the mouse pointer in the video")))
        self.explain(v, "All of this is used from the next time the replay or a recording starts.")

    def page_sound(self, v, pid):
        v.addWidget(self.bind(pid, "desktop_audio", QCheckBox("Record the desktop sound")))
        v.addWidget(self.bind(pid, "desktop_source", self.combo(self.devices("output"))))
        self.explain(v, "What you hear: the game, voice chat, music. “What is playing now” follows your "
                        "default output.")
        v.addWidget(self.bind(pid, "mic", QCheckBox("Record the microphone")))
        v.addWidget(self.bind(pid, "mic_source", self.combo(self.devices("input"))))
        self.labels["mickey"] = self.explain(v, "")
        self.caption(v, "Microphone boost")
        v.addWidget(self.bind(pid, "mic_gain_db", QSpinBox()))
        self.w["mic_gain_db"].setRange(0, 20)
        self.w["mic_gain_db"].setSuffix(" dB")
        self.explain(v, "Makes a quiet microphone louder in your clips only (the system's microphone level is not "
                        "changed). Use the test below: speak normally and aim for the bar's middle.")
        v.addWidget(self.bind(pid, "separate_tracks", QCheckBox("Also keep the desktop sound and the microphone as "
                                                                  "separate tracks")))
        self.explain(v, "Track 1 always has both mixed, so every player and website hears your voice. With this on, "
                        "tracks 2 and 3 hold the desktop sound and the microphone alone, for video editors.")
        row = QHBoxLayout()
        self.test_btn = QPushButton("Test the microphone (3 s)")
        self.test_btn.setEnabled(not self.readonly)
        self.test_btn.clicked.connect(self.mic_test)
        row.addWidget(self.test_btn)
        self.meter = QProgressBar()
        self.meter.setRange(0, 100)
        self.meter.setTextVisible(False)
        row.addWidget(self.meter, 1)
        v.addLayout(row)
        self.labels["meter"] = self.explain(v, "Speak while the bar runs: it shows how loud the microphone is.")

    def page_hotkeys(self, v, pid):
        v.addWidget(self.bind(pid, "hotkeys_enabled",
                              QCheckBox("Enable global overlay hotkeys (Alt+Z, Alt+F9, Alt+F10, \u2026)")))
        self.explain(v, "Off by default so overlay hotkeys do not intercept keys from other apps or games until "
                        "you turn them on. When off, you can still open the panel from the app menu or Settings.")
        self.explain(v, "When enabled, they work in full-screen games too. A key that something else on this "
                        "computer uses is refused, with the reason.")
        self.key_rows = {}
        for a in settings.HOTKEY_ACTIONS:
            card = QFrame()
            card.setObjectName("card")
            h = QHBoxLayout(card)
            lab = QLabel(nice(settings.HOTKEY_TEXTS[a]))
            lab.setFont(self.lk.font(12))
            lab.setMinimumWidth(self.lk.px(330))
            h.addWidget(lab)
            caps = QWidget()
            QHBoxLayout(caps).setContentsMargins(0, 0, 0, 0)
            h.addWidget(caps, 1)
            ch = QPushButton("Change…")
            ch.setEnabled(not self.readonly)
            ch.clicked.connect(lambda _c=False, act=a: self.change_key(act))
            h.addWidget(ch)
            clear = QPushButton("None")
            clear.setEnabled(not self.readonly)
            clear.clicked.connect(lambda _c=False, act=a: (self.set_value("key_" + act, ""), self.load()))
            h.addWidget(clear)
            v.addWidget(card)
            self.key_rows[a] = caps
            self.page_keys[pid].append("key_" + a)
        self.explain(v, "The FPS key works inside the game (MangoHud reads it). The benchmark key defaults to "
                        "Alt+Shift+F2 so it does not collide with MangoHud's own Shift+F2 frame-log key.")
        self.section(v, "On screen")
        self.caption(v, "Status sign (REPLAY / REC) and messages")
        v.addWidget(self.bind(pid, "dot", self.combo((("top-right", "Top right"), ("top-left", "Top left"),
                                                        ("bottom-right", "Bottom right"),
                                                        ("bottom-left", "Bottom left"), ("off", "Off")))))
        self.explain(v, "Pick a corner your game keeps free (for example away from the kill feed).")
        self.caption(v, "The panel opens at")
        v.addWidget(self.bind(pid, "panel_corner", self.combo((("top", "Top"), ("left", "Left"), ("right", "Right")))))

    def page_fps(self, v, pid):
        self.explain(v, "The FPS counter and the benchmark come from MangoHud, started by the game's launch option. "
                        "Use the ONE line below (it is Game Mode's line when Game Mode is installed): it gives Game "
                        "Mode, the counter and the frame logs together.")
        self.caption(v, "Steam launch option (game → Properties → Launch options)")
        row = QHBoxLayout()
        self.launch = QLineEdit()
        self.launch.setReadOnly(True)
        row.addWidget(self.launch, 1)
        cp = QPushButton("Copy")
        cp.clicked.connect(lambda: QApplication.clipboard().setText(self.launch.text()))
        row.addWidget(cp)
        v.addLayout(row)
        self.labels["fpskeys"] = self.explain(v, "")
        v.addWidget(self.bind(pid, "gpu_stats", QCheckBox("Show the graphics card's numbers in the panel")))
        self.explain(v, "Temperature, load, memory, clock, fan and power, read only while the panel is open.")
        row = QHBoxLayout()
        b = QPushButton("Open the benchmark results")
        b.clicked.connect(lambda: self.on_results and self.on_results())
        row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)

    # ------------------------------------------------------------ Performance overlay
    def page_perf(self, v, pid):
        px = self.lk.px
        self.hud_caps = hud.caps()
        self.labels["hudintro"] = self.explain(v, "")
        self.labels["hudnote"] = self.explain(v, "")
        self.labels["hudnote"].setObjectName("warn")
        self.section(v, "How games get the overlay")
        self.labels["hudhow"] = self.explain(v, HUD_HOW_TEXT)
        top = QHBoxLayout()
        top.setSpacing(px(18))
        left = QVBoxLayout()
        left.setSpacing(px(4))
        self.section(left, "Preset")
        self.hud_presets = {}
        grp = QButtonGroup(self)
        for value, text in hud.PRESET_NAMES:
            rb = QRadioButton(text)
            rb.setFont(self.lk.font(12, bold=True))
            rb.setEnabled(not self.readonly)
            grp.addButton(rb)
            rb.toggled.connect(lambda on, val=value: on and not self.loading and self.pick_preset(val))
            left.addWidget(rb)
            ex = QLabel(hud.PRESET_HELP[value])
            ex.setObjectName("explain")
            ex.setWordWrap(True)
            ex.setFont(self.lk.font(10))
            ex.setContentsMargins(px(24), 0, 0, px(4))
            left.addWidget(ex)
            self.hud_presets[value] = rb
        left.addStretch(1)
        top.addLayout(left, 2)
        from .hudpreview import HudPreview
        right = QVBoxLayout()
        self.section(right, "Preview")
        self.hud_preview = HudPreview(self.lk, scale=1.0)
        self.hud_preview.setMinimumSize(px(480), px(270))
        self.hud_preview.set_zoom(2)
        right.addWidget(self.hud_preview)
        self.hud_zoom = QCheckBox("Close-up (2\u00d7): the corner it sits in")
        self.hud_zoom.setChecked(True)
        self.hud_zoom.toggled.connect(lambda on: self.hud_preview.set_zoom(2 if on else 1))
        right.addWidget(self.hud_zoom)
        cap = QLabel("Moving sample numbers over a stand-in game: what the game shows with these settings.")
        cap.setObjectName("explain")
        cap.setWordWrap(True)
        cap.setFont(self.lk.font(10))
        right.addWidget(cap)
        top.addLayout(right, 3)
        v.addLayout(top)

        self.section(v, "What it shows")
        self.explain(v, "Tick what you want; the preset becomes Custom. Greyed items: this computer cannot give "
                        "them (the reason is under the group), or the row they belong to is off.")
        self.hud_checks = {}
        grid = QHBoxLayout()
        grid.setSpacing(px(18))
        cols = [QVBoxLayout() for _ in range(3)]
        placement = {"frame": 0, "graph": 0, "session": 0, "gpu": 1, "cpu": 2, "mem": 2, "history": 2}
        for gid, gname in hud.GROUPS:
            col = cols[placement[gid]]
            lab = QLabel(gname)
            lab.setObjectName("section")
            lab.setFont(self.lk.font(13, bold=True))
            col.addSpacing(px(6))
            col.addWidget(lab)
            for item, (g, text, _k, _need, hlp) in hud.ITEMS.items():
                if g != gid:
                    continue
                cb = QCheckBox(text)
                cb.setToolTip(hlp)
                cb.toggled.connect(lambda on, it=item: not self.loading and self.toggle_item(it, on))
                col.addWidget(cb)
                self.hud_checks[item] = cb
            why = QLabel("")
            why.setObjectName("explain")
            why.setWordWrap(True)
            why.setFont(self.lk.font(10))
            col.addWidget(why)
            self.labels["hudwhy_" + gid] = why
        for col in cols:
            col.addStretch(1)
            grid.addLayout(col, 1)
        v.addLayout(grid)

        self.section(v, "Layout")
        form = QHBoxLayout()
        form.setSpacing(px(18))
        c1, c2 = QVBoxLayout(), QVBoxLayout()
        self.caption(c1, "Position")
        c1.addWidget(self.bind(pid, "hud_position", self.combo(
            (("top-left", "Top left"), ("top-center", "Top centre"), ("top-right", "Top right"),
             ("bottom-left", "Bottom left"), ("bottom-right", "Bottom right")))))
        self.caption(c1, "Offset from the edge (pixels): across, down / up")
        off = QHBoxLayout()
        for key in ("hud_offset_x", "hud_offset_y"):
            sp = self.bind(pid, key, QSpinBox())
            sp.setRange(0, 4000)
            sp.setSingleStep(10)
            sp.setSuffix(" px")
            off.addWidget(sp)
        c1.addLayout(off)
        self.caption(c1, "Size")
        sz = self.bind(pid, "hud_scale", QSpinBox())
        sz.setRange(50, 300)
        sz.setSingleStep(10)
        sz.setSuffix(" %")
        c1.addWidget(sz)
        self.caption(c1, "Background opacity")
        op = self.bind(pid, "hud_opacity", QSpinBox())
        op.setRange(0, 100)
        op.setSingleStep(5)
        op.setSuffix(" %")
        c1.addWidget(op)
        self.caption(c2, "Arrangement")
        c2.addWidget(self.bind(pid, "hud_layout", self.combo((("vertical", "Table (rows)"),
                                                              ("horizontal", "One line across the top")))))
        self.caption(c2, "Label colour")
        c2.addWidget(self.bind(pid, "hud_labels", self.combo((("classic", "Color-coded"),
                                                              ("accent", "Accent colour"),
                                                              ("plain", "Same as the numbers")))))
        self.caption(c2, "Number colour")
        c2.addWidget(self.bind(pid, "hud_text_colour", self.combo(TEXT_COLOURS)))
        c2.addWidget(self.bind(pid, "hud_outline", QCheckBox("Outlined text (readable on bright scenes)")))
        c2.addWidget(self.bind(pid, "hud_compact", QCheckBox("Compact (tighter rows, short names)")))
        c2.addStretch(1)
        form.addLayout(c1, 1)
        form.addLayout(c2, 1)
        v.addLayout(form)

        self.section(v, "Behaviour")
        self.caption(v, "At the game's start")
        v.addWidget(self.bind(pid, "hud_start", self.combo((("hidden", "Hidden: show it with the key"),
                                                            ("shown", "Shown")))))
        self.caption(v, "FPS number updates every")
        sp = self.bind(pid, "hud_sampling_ms", QSpinBox())
        sp.setRange(100, 2000)
        sp.setSingleStep(100)
        sp.setSuffix(" ms")
        v.addWidget(sp)
        self.explain(v, "A shorter time makes the number jumpier. The average and the 1 % / 0.1 % lows count every "
                        "frame from the game's start; the reset key starts them again (for example at a new round).")
        self.labels["hudkeys"] = self.explain(v, "")
        self.page_keys[pid] += ["hud_preset", "hud_items"]

    def hud_state(self):
        s = settings.load()
        return s, hud.model(s)

    def pick_preset(self, value):
        ok, why = apply_many({"hud_preset": value})
        self.labels["saved_perf"].setText(self.hud_saved_text() if ok else why)
        self.update_live()

    def toggle_item(self, item, on):
        s, m = self.hud_state()
        vals = hud.custom_from(s)
        items = set(m["items"])
        (items.add if on else items.discard)(item)
        vals["hud_items"] = hud.items_text(items)
        ok, why = apply_many(vals)
        self.labels["saved_perf"].setText(self.hud_saved_text() if ok else why)
        self.update_live()

    def hud_saved_text(self):
        return ("Saved. A running game picks it up at once (the overlay hides again: press %s to show it)."
                % (settings.load()["key_fps"] or "its key"))

    def refresh_hud(self):
        """Preset buttons, ticks, greyed items and the preview from the settings in force."""
        if not hasattr(self, "hud_checks"):
            return
        s, m = self.hud_state()
        caps = self.hud_caps
        on = hud.shown(m, caps)
        was = self.loading
        self.loading = True
        try:
            for value, rb in self.hud_presets.items():
                rb.setChecked(value == m["preset"])
            for item, cb in self.hud_checks.items():
                cb.setChecked(item in m["items"] and item not in caps)
                need = hud.ITEMS[item][3]
                row_off = bool(need) and need not in on
                cb.setEnabled(not self.readonly and item not in caps and not row_off)
                tip = hud.ITEMS[item][4]
                if item in caps:
                    tip = "Not on this computer: " + caps[item]
                elif row_off:
                    tip = "Shown in the %s row: tick that first" % hud.ITEMS[need][1]
                cb.setToolTip(tip)
            for key in hud.LOOK_KEYS:
                wd = self.w.get(key)
                val = m.get(key)
                if isinstance(wd, QCheckBox):
                    wd.setChecked(bool(val))
                elif isinstance(wd, QComboBox):
                    wd.setCurrentIndex(max(0, wd.findData(val)))
                elif isinstance(wd, QSpinBox):
                    wd.setValue(int(val))
        finally:
            self.loading = was
        for gid, _g in hud.GROUPS:
            whys = {}
            for item, (g, text, _k, _n, _h) in hud.ITEMS.items():
                if g == gid and item in caps:
                    whys.setdefault(caps[item], []).append(text)
            self.labels["hudwhy_" + gid].setText("\n".join("Not here: %s (%s)." % (", ".join(v), k)
                                                           for k, v in whys.items()))
            self.labels["hudwhy_" + gid].setVisible(bool(whys))
        self.hud_preview.set_state(s, caps, hud.card_name())
        if not hasattr(self, "_gm_opts"):                # Game Mode's line: asked once per window
            self._gm_opts = stats.mango_env_options(stats.gamemode_line() or "")
        line = self._gm_opts
        notes = []
        if s["hud_start"] == "shown" and line.get("no_display"):
            notes.append("Game Mode's launch option starts every game with the overlay hidden, so it shows after "
                         "%s." % (s["key_fps"] or "its key"))
        if not hud.counter_lib():
            notes.append("The in-game counter is not installed: the overlay cannot show in games yet.")
        self.labels["hudnote"].setText(" ".join(notes))
        self.labels["hudnote"].setVisible(bool(notes))
        self.labels["hudintro"].setText(
            "Numbers over your game: FPS, the average and the 1 %% / 0.1 %% lows, frame time and its graph, graphics "
            "card, processor and memory. Press %s in a game to show or hide it (it starts hidden)." % (s["key_fps"] or "its key"))
        self.labels["hudkeys"].setText(
            "Keys in the game: %s shows / hides the overlay · %s starts the average and lows again · %s logs a "
            "benchmark run. Change them on the Hotkeys page." % (s["key_fps"] or "none", s["key_hud_reset"] or "none",
                                                                  s["key_bench"] or "none"))

    def page_storage(self, v, pid):
        self.labels["used"] = self.caption(v, "")
        row = QHBoxLayout()
        ob = QPushButton("Open the clips folder")
        ob.clicked.connect(self.open_folder)
        row.addWidget(ob)
        row.addStretch(1)
        v.addLayout(row)
        self.explain(v, "The folder is set on the Recording page; every game gets its own folder inside.")
        self.caption(v, "Move clips older than this to the Trash")
        v.addWidget(self.bind(pid, "cleanup_days", QSpinBox()))
        self.w["cleanup_days"].setRange(0, 3650)
        self.w["cleanup_days"].setSpecialValueText("never (off)")
        self.w["cleanup_days"].setSuffix(" days")
        self.explain(v, "Off unless you set it. Only clips the overlay saved are moved, never other files; they "
                        "stay in the Trash until you empty it. Checked once an hour while the overlay runs.")

    # ------------------------------------------------------------ values
    @staticmethod
    def devices(kind):
        out = [("", "What is playing now" if kind == "output" else "The default microphone")]
        try:
            import subprocess
            r = subprocess.run(["pactl", "list", "short", "sources"], capture_output=True, text=True, timeout=3)
            for line in r.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) > 1:
                    name = parts[1]
                    if kind == "output" and name.endswith(".monitor"):
                        out.append((name, name[:-8].split(".", 1)[-1] + " (what it plays)"))
                    elif kind == "input" and not name.endswith(".monitor"):
                        out.append((name, name.split(".", 1)[-1]))
        except Exception:                                # noqa: BLE001
            pass
        return out

    @staticmethod
    def clear_layout(lay):
        while lay.count():
            it = lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
            elif it.layout():
                SettingsWindow.clear_layout(it.layout())

    def load(self):
        self.loading = True
        try:
            s = settings.load()
            for k, wd in self.w.items():
                val = s.get(k)
                if isinstance(wd, QCheckBox):
                    wd.setChecked(bool(val))
                elif isinstance(wd, QComboBox):
                    i = wd.findData(val)
                    if i < 0 and val:
                        wd.addItem(str(val), val)
                        i = wd.findData(val)
                    wd.setCurrentIndex(max(0, i))
                elif isinstance(wd, QSpinBox):
                    wd.setValue(int(val))
                elif isinstance(wd, QLineEdit):
                    wd.setText(val or "")
            self.quality2.setCurrentIndex(max(0, self.quality2.findData(s["quality"])))
            for value, rb in self.backend_buttons.items():
                rb.setChecked(value == s["backend"])
            for a, caps in self.key_rows.items():
                self.clear_layout(caps.layout())
                caps.layout().addLayout(self.keycap_row(s.get("key_" + a, "")))
            lay = self.start_keys.layout()
            self.clear_layout(lay)
            for a in settings.HOTKEY_ACTIONS:
                rw = QWidget()
                h = QHBoxLayout(rw)
                h.setContentsMargins(0, 0, 0, 0)
                lab = QLabel(nice(settings.HOTKEY_TEXTS[a]))
                lab.setMinimumWidth(self.lk.px(330))
                h.addWidget(lab)
                h.addLayout(self.keycap_row(s.get("key_" + a, "")))
                lay.addWidget(rw)
            if not self.readonly:
                try:
                    self.launch.setText(stats.launch_option())
                except OSError:
                    self.launch.setText("")
        finally:
            self.loading = False
        self.update_live()
        self.refresh_live()

    def update_live(self):
        """Texts computed from the values (memory, MB per minute, file name example, keys)."""
        s = settings.load()
        from ..engine import length_text, stamp
        eff_secs, was_capped, cap_bytes = plan.capped_replay_seconds(s)
        eff_bytes = int(plan.bytes_per_second(s) * (eff_secs + plan.SEGMENT_SECONDS))
        if was_capped and cap_bytes:
            self.labels["ram"].setText(
                "Memory while the replay runs: capped to %s (%s; %s requested at %s Mbit/s, 5%% RAM limit %s)." % (
                    fmt.size(eff_bytes), length_text(eff_secs), length_text(s["replay_seconds"]),
                    s["bitrate_now"], fmt.size(cap_bytes)))
        else:
            self.labels["ram"].setText("Memory while the replay runs: about %s (%s at %s Mbit/s)." % (
                fmt.size(plan.ring_bytes(s)), length_text(s["replay_seconds"]), s["bitrate_now"]))
        self.labels["mbmin"].setText("About %s per minute of video (%s Mbit/s)." % (
            fmt.size(mb_per_minute(s["bitrate_now"]) * 1_000_000), s["bitrate_now"]))
        self.labels["naming"].setText("Every game gets its own folder, for example: %s" % os.path.join(
            settings.clips_root(s), "Example game", "Example game %s replay.%s" % (stamp(), s["container"])))
        self.labels["mickey"].setText("The microphone key (%s) switches it on and off in your clips (the sign in the "
                                      "corner says MIC or MIC OFF); voice chat still hears you." % (s["key_mic"] or "none set"))
        self.labels["fpskeys"].setText("Performance overlay: %s in the game (shows / hides it; set it up on the "
                                       "Performance overlay page).   Benchmark: %s starts a run "
                                       "(MangoHud logs 60 s); the runs are in the benchmark results." % (
                                           s["key_fps"] or "none", s["key_bench"] or "none"))
        self.labels["howto"].setText("With the replay on, press %s in a game to save the last %s. A small REPLAY "
                                     "sign in the corner shows that it is on." % (
                                         s["key_save_replay"] or "the save key", length_text(s["replay_seconds"])))
        self.w["bitrate"].setEnabled(not self.readonly and s["quality"] == "custom")
        self.refresh_hud()

    def refresh_live(self):
        """State that changes outside this window (Getting started, Storage)."""
        st = client.status()
        s = settings.load()
        from .. import engine
        on = bool(st.get("replay"))
        self.labels["state"].setText("Instant replay: %s%s" % ("ON" if on else "OFF",
                                     "   ·   recording" if st.get("recording") else ""))
        if engine.backend_choice(s) == "gsr":
            how = ("Capture: gpu-screen-recorder — records the window in front, on the graphics card. Your "
                   "graphics card does not allow recording the whole screen with it.")
        elif gsr.binary() and s["backend"] == "ffmpeg":
            how = "Capture: screen grab — the whole screen (chosen on the Capture page)."
        else:
            how = ("Capture: screen grab — the whole screen, copied by the processor (gpu-screen-recorder is "
                   "not installed).")
        if st.get("backend") == "ffmpeg" and engine.backend_choice(s) == "gsr":
            how += " Running now: the screen grab (gpu-screen-recorder did not start)."
        self.labels["method"].setText(how)
        self.try_btn.setText("The instant replay is on" if on else "Try it: turn the instant replay on")
        self.try_btn.setEnabled(not on and not self.readonly)
        u = storage.usage(settings.clips_root(s))
        self.labels["used"].setText("Clips: %s in %d file%s, %d game folder%s.%s" % (
            fmt.size(u["bytes"]), u["count"], "" if u["count"] == 1 else "s", u["games"], "" if u["games"] == 1 else "s",
            "   Free on the disk: %s." % fmt.size(u["free"]) if u["free"] is not None else ""))

    def reset(self, pid):
        d = settings.defaults()
        vals = {k: d[k] for k in self.page_keys[pid] if k in d}
        ok, why = apply_many(vals)
        if ok and any(k.startswith("key_") for k in vals):
            try:
                stats.write_mango()
            except OSError:
                pass
        self.load()
        self.labels["saved_" + pid].setText("Back to the defaults." if ok else why)

    # ------------------------------------------------------------ actions
    def show_page(self, pid):
        if pid not in self.nav_rows:
            pid = "start"
        self.current = pid
        for p, b in self.nav_rows.items():
            b.setChecked(p == pid)
        self.stack.setCurrentIndex([p for p, _t, _s in PAGES].index(pid))
        if pid in ("start", "storage") and "state" in self.labels:
            self.refresh_live()

    def try_it(self):
        rc, res = client.send("REPLAY on")
        s = settings.load()
        self.labels["saved_start"].setText(
            "The instant replay is on. Play a little, then press %s." % s["key_save_replay"] if rc == 0
            else res.get("why", ""))
        self.refresh_live()

    def change_key(self, action):
        d = KeyDialog(self, action, settings.load().get("key_" + action, ""))
        if d.exec() == QDialog.DialogCode.Accepted and d.value() is not None:
            self.set_value("key_" + action, d.value())
            self.load()

    def pick_folder(self):
        """Recording > Browse...: the shell's folder picker; filedialog.folder returns the folder
        as a str and "" when cancelled (then nothing changes)."""
        if self.readonly:
            return
        try:
            from nfua_common.qt import filedialog
            start = os.path.expanduser(self.w["folder"].text().strip()) or settings.videos_dir()
            path = filedialog.folder(self, "Folder for clips", folder=start)
        except Exception:                                # noqa: BLE001  (no picker at all: the field stays)
            path = ""
        if isinstance(path, str) and path:
            self.w["folder"].setText(path)
            self.set_value("folder", path)

    def open_folder(self):
        folder = settings.clips_root()
        os.makedirs(folder, exist_ok=True)
        hotkeys.launch([os.environ.get("NFUA_OVERLAY_OPEN", "xdg-open"), folder])

    def mic_test(self):
        """3 s of the chosen microphone, its loudness on the bar (nothing is saved)."""
        if self.readonly or (self.meter_proc and self.meter_proc.state() != QProcess.ProcessState.NotRunning):
            return
        s = settings.load()
        rd = plan.reader("mic", s["mic_source"] or plan.default_source("mic"), 1)
        if not rd:
            self.labels["meter"].setText("No microphone found.")
            return
        p = QProcess(self)
        self.meter_proc = p
        self.meter_peak = 0
        self.test_btn.setEnabled(False)
        p.readyReadStandardOutput.connect(self._meter_data)
        p.start(rd[0], rd[1:])
        QTimer.singleShot(3000, self._meter_end)

    def _meter_data(self):
        data = bytes(self.meter_proc.readAllStandardOutput())
        if len(data) < 2:
            return
        import array
        a = array.array("h")
        a.frombytes(data[:len(data) // 2 * 2])
        gain = 10 ** (settings.load()["mic_gain_db"] / 20.0)       # what the clip gets, after the boost
        peak = min(32767, int((max(abs(x) for x in a) if a else 0) * gain))
        self.meter_peak = max(self.meter_peak, peak)
        self.meter.setValue(min(100, int(peak * 100 / 32767)))

    def _meter_end(self):
        if self.meter_proc:
            self.meter_proc.kill()
            self.meter_proc.waitForFinished(1000)
        self.test_btn.setEnabled(not self.readonly)
        level = int(self.meter_peak * 100 / 32767)
        self.labels["meter"].setText("Loudest: %d %%. %s" % (level, "Good." if level > 20 else
                                     "Very quiet: check the microphone or its level in the Sound settings."))
        self.meter.setValue(0)

    # ------------------------------------------------------------ window
    def restyle(self):
        """Dark <-> Light while the window exists: its own sheet is built from look.C, which the
        application's restyle has just switched (the app sheet alone leaves this one stale)."""
        self.setStyleSheet(self.sheet())

    def showEvent(self, ev):
        super().showEvent(ev)
        self.setStyleSheet(self.sheet())
        self.timer.start()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self.timer.stop()

    def closeEvent(self, ev):
        super().closeEvent(ev)
        if self.on_close:
            self.on_close()

    def debug(self, cmd):
        """For the tests (panel socket SETTINGSDEBUG): {"set": [key, value]}, {"page": id},
        {"reset": page}, {"test_mic": 1}; answers the window's texts and values."""
        if "set" in cmd:
            key, val = cmd["set"]
            wd = self.w.get(key)
            if key == "backend":
                self.backend_buttons[val].setChecked(True)
            elif isinstance(wd, QComboBox):
                wd.setCurrentIndex(wd.findData(val))
            elif isinstance(wd, QCheckBox):
                wd.setChecked(bool(val))
            elif isinstance(wd, QSpinBox):
                wd.setValue(int(val))
            elif isinstance(wd, QLineEdit):
                wd.setText(val)
                wd.editingFinished.emit()
        if "page" in cmd:
            self.show_page(cmd["page"])
        if "reset" in cmd:
            self.reset(cmd["reset"])
        if "test_mic" in cmd:
            self.mic_test()
        if "hud_preset" in cmd:
            self.hud_presets[cmd["hud_preset"]].setChecked(True)
        if "hud_item" in cmd:
            self.hud_checks[cmd["hud_item"][0]].setChecked(bool(cmd["hud_item"][1]))
        if "hud_zoom" in cmd:
            self.hud_zoom.setChecked(bool(cmd["hud_zoom"]))
        if "hud_freeze" in cmd:
            self.hud_preview.freeze(bool(cmd["hud_freeze"]))
        if "hud_caps" in cmd:                            # tests: what this computer gives, as a stand-in
            self.hud_caps = dict(cmd["hud_caps"])
            self.refresh_hud()
        return {"page": self.current, "labels": {k: lab.text() for k, lab in self.labels.items()},
                "values": {k: self.value_of(w) for k, w in self.w.items()},
                "enabled": {k: w.isEnabled() for k, w in self.w.items()},
                "meter": self.meter.value(), "visible": self.isVisible(),
                "nav": [p for p, b in self.nav_rows.items() if b.isChecked()],
                "hud": {"preset": [p for p, b in self.hud_presets.items() if b.isChecked()],
                        "checked": [i for i, c in self.hud_checks.items() if c.isChecked()],
                        "greyed": [i for i, c in self.hud_checks.items() if not c.isEnabled()],
                        "tips": {i: c.toolTip() for i, c in self.hud_checks.items()},
                        "preview": [self.hud_preview.mapToGlobal(self.hud_preview.rect().topLeft()).x(),
                                    self.hud_preview.mapToGlobal(self.hud_preview.rect().topLeft()).y(),
                                    self.hud_preview.width(), self.hud_preview.height()]}}
