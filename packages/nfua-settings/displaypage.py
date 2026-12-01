"""System > Advanced display: everything about the picture and its input lag in one place
(display.py does the reading and the changing; this file draws).

Readouts: monitor, connection, resolution, the real refresh rate of the mode in force, colour
format, scale, G-SYNC, compositor, the driver's Sync to VBlank and Allow Flipping, graphics
card and driver, the GPU's power cap, the frame cap of Proton games; and a line that turns
amber when something adds input lag against this PC's set-up.

Nothing blocks the window: one worker at a time talks to the tools. Read when the page is
shown, when the window gets the focus, on the Refresh link, when Qt reports another screen
mode, and when xfwm4's settings change (`xfconf-query -m`, a child that runs only while the
page is shown). No timer polls anything.
"""
from PyQt6.QtCore import QEvent, QProcess, QThread, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

import controls
import display
import look
import store
from model import SetError

_threads = set()
ROWS = (("monitor", "Monitor"), ("connection", "Connection"), ("link", "Cable & link health"),
        ("resolution", "Desktop resolution"),
        ("rate", "Refresh rate"), ("metamode", "X metamode"), ("colour", "Colour format"),
        ("colour_depth", "Bit depth & dithering"), ("scale", "Scale"), ("gsync", "Variable refresh (driver)"),
        ("vrr", "Variable refresh (monitor)"), ("compositor", "Compositor (xfwm4)"), ("vsync", "Sync to VBlank (driver)"),
        ("flipping", "Allow Flipping (driver)"), ("gpu", "Graphics card"), ("driver", "Driver"),
        ("power", "GPU power cap"), ("cap", "Frame cap for games (Proton)"))
SWITCH_KEYS = ("gsync", "nv.SyncToVBlank", "nv.AllowFlipping", "display-cap")
NO_LAG = "Nothing here adds input lag: compositor off, variable refresh off, the monitor's highest refresh rate."
NA = "Not available"


class Job(QThread):
    done = pyqtSignal(object, object, object)       # tag, result, error text or None

    def __init__(self, tag, fn):
        super().__init__()
        self.tag, self.fn = tag, fn

    def run(self):
        try:
            self.done.emit(self.tag, self.fn(), None)
        except (store.Missing, SetError) as e:
            self.done.emit(self.tag, None, str(e))
        except Exception as e:                      # the page must survive anything a tool does
            self.done.emit(self.tag, None, "failed: %s" % e)


def on_off(v):
    return NA if v is None else ("On" if v else "Off")


def lines(d):
    """{row key: text} of one reading (display.read())."""
    e = d.get("errors", {})
    out = {k: NA for k, _t in ROWS}
    o = d["outputs"][0] if d.get("outputs") else None
    nv = d.get("nv") or {}
    if o:
        size = " (%d × %d mm)" % (o["width_mm"], o["height_mm"]) if o["width_mm"] else ""
        out["monitor"] = (o["name"] or "(no name in the EDID)") + size
        out["connection"] = "%s (%s)" % (o["connection"], o["output"])
        more = [x["name"] or x["output"] for x in d["outputs"][1:]]
        if more:
            out["monitor"] += "   ·   also connected: %s (Display page: Select a display)" % ", ".join(more)
        cur = o["current"]
        if cur:
            out["resolution"] = "%d × %d" % (cur["w"], cur["h"])
            best = display.top_rate(o)
            out["rate"] = display.rate_text(cur["rate"]) + (
                "   ·   the monitor's highest here" if best and cur["rate"] >= best - 0.5 else
                "   ·   the monitor offers %s" % display.rate_text(best) if best else "")
        else:
            out["resolution"] = out["rate"] = "No mode in force (black screen): %s" % display.BLACK_FIX
        if o["range"]:
            text = "%d to %d Hz (from the EDID)" % o["range"]
            meta = nv.get("CurrentMetaMode") or ""
            if "AllowGSYNCCompatible=Off" in meta:
                text += "   ·   variable refresh is blocked in the X configuration"
            elif nv.get("DisplayVRREnabled") == "1":
                text += "   ·   in use now"
            out["vrr"] = text
        else:
            out["vrr"] = "The monitor reports no variable refresh range"
    elif "outputs" in e:
        out["monitor"] = NA + ": " + e["outputs"]
    else:
        out["monitor"] = "No monitor is connected"
    meta = nv.get("CurrentMetaMode")
    if meta:
        out["metamode"] = meta.split("::", 1)[1].strip() if "::" in meta else meta.strip()
        if display.TOKEN not in meta:
            out["metamode"] += "   ·   NO %s: G-SYNC is permitted" % display.TOKEN
    if nv.get("CurrentColorSpace") is not None:
        bits = [display.COLOUR_SPACE.get(nv["CurrentColorSpace"], "format %s" % nv["CurrentColorSpace"])]
        if nv.get("ColorRange") is not None:
            bits.append(display.COLOUR_RANGE.get(nv["ColorRange"], "range %s" % nv["ColorRange"]))
        if nv.get("Dithering") is not None:
            bits.append("dithering %s" % {"0": "auto", "1": "on", "2": "off"}.get(nv["Dithering"], nv["Dithering"]))
        out["colour"] = ", ".join(bits)
    main, details = display.scale_parts(d.get("scale") or {})
    if main:                            # the real effective scale (175 % at 1.75x), GDK's whole number only a detail
        out["scale"] = main + ("   ·   " + ", ".join(details) if details else "")
    g = d.get("gsync")
    if g and g.get("supported", True):
        if g.get("backend", "gsync") == "gsync":
            out["gsync"] = "%s   ·   indicator %s, permission %s" % (on_off(g["on"]), "on" if g["indicator"] else "off",
                                                                   "given" if g["permission"] else "not given")
        else:
            out["gsync"] = on_off(g["on"])
    elif "gsync" in e:
        out["gsync"] = NA + ": " + e["gsync"]
    if d.get("compositor") is not None:
        out["compositor"] = on_off(d["compositor"])
    for key, attr in (("vsync", "SyncToVBlank"), ("flipping", "AllowFlipping")):
        if nv.get(attr) is not None:
            out[key] = on_off(nv[attr] == "1")
    gpu = d.get("gpu") or {}
    if gpu.get("name"):                 # the card's own name, any vendor (display.gpu through nfua_common.gpu)
        out["gpu"] = gpu["name"] + ("   ·   also: %s" % ", ".join(gpu["others"]) if gpu.get("others") else "")
    if gpu.get("cap"):                  # only a card on NVIDIA's driver reports a power cap
        out["power"] = gpu["cap"] + ("   ·   %s" % gpu["cap_card"] if gpu.get("cap_card") else "") + \
            ("   ·   the card's own limit is %s; changed on Display > Graphics" % gpu["cap_max"]
             if gpu.get("cap_max") and gpu["cap_max"] != gpu["cap"] else "")
    drv = gpu.get("driver") or ""
    if nv.get("NvidiaDriverVersion") and drv in ("", "nvidia"):     # nvidia-smi gave no version: the driver's own
        drv = "nvidia %s" % nv["NvidiaDriverVersion"]
    if drv:                             # the kernel driver and its version as the system names them (no vendor prefix)
        out["driver"] = drv
    cap = d.get("cap") or {}
    got = sorted({v for v in cap.values() if v is not None})
    if got:
        out["cap"] = ("%d fps" % got[0] if got[0] else "none") + ("" if len(got) == 1 else " (DXVK and VKD3D differ: %s)" %
                                                                 ", ".join(str(x) for x in got))
        out["cap"] += "   ·   stored in %s" % store.tilde(display.cap_file())
    elif "cap" in e:
        out["cap"] = "none: " + e["cap"]
    lk = d.get("link") or {}
    if lk.get("badge"):
        out["link"] = "%s   ·   %s" % (lk["badge"], lk.get("summary", ""))
        if lk.get("probe_note"):
            out["link"] += "   (%s)" % lk["probe_note"]
        out["colour_depth"] = "%s · Dithering: %s" % (lk.get("dither_depth", "Unknown"), lk.get("dithering", "Unknown"))
    return out


class AdvancedDisplayWidget(QWidget):
    settled = pyqtSignal()            # nothing running and nothing waiting (tests wait on it)
    updated = pyqtSignal(object)      # a new reading is shown (the controls of the page follow it)
    job_done = pyqtSignal(str, object, object)      # a change finished: tag, result, error text or None

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.busy = False
        self.want_read = False
        self.todo = []                # (tag, function) waiting, in order
        self.reads = 0
        self.data = None
        self.watch = None             # QProcess: xfconf-query -m (only while shown)
        self._live = []
        self.destroyed.connect(lambda *_a, live=self._live: [(p.kill(), p.waitForFinished(500)) for p in list(live)])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)
        self.lay = lay
        self.lag = QLabel("Reading the display…")
        self.lag.setObjectName("dim")
        self.lag.setWordWrap(True)
        controls.selectable(self.lag)
        lay.addWidget(self.lag)
        lay.addSpacing(6)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        grid.setColumnMinimumWidth(0, 210)
        grid.setColumnStretch(1, 1)
        self.labels = {}
        self.values = {}
        for r, (key, title) in enumerate(ROWS):
            name = QLabel(title)
            name.setObjectName("dim")
            grid.addWidget(name, r, 0, Qt.AlignmentFlag.AlignTop)
            val = QLabel("")
            val.setWordWrap(True)
            controls.selectable(val)
            look.styled(val, "font-size:14px;")
            grid.addWidget(val, r, 1)
            self.labels[key] = name
            self.values[key] = val
        lay.addLayout(grid)
        row = QHBoxLayout()
        self.refresh = QPushButton("Refresh")
        self.refresh.setObjectName("link")
        self.refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh.clicked.connect(self.reread)
        row.addWidget(self.refresh)
        row.addStretch(1)
        lay.addLayout(row)
        if win is not None:
            win.installEventFilter(self)
            if hasattr(win, "changed"):
                win.changed.connect(self._item_changed)
        self._screens = []
        self.reread()

    # ---- showing
    def _show(self, d):
        self.data = d
        for key, text in lines(d).items():
            self.values[key].setText(text)
        lk_tone = (d.get("link") or {}).get("tone")
        if lk_tone in ("ok", "warn", "err"):
            self.values["link"].setObjectName(lk_tone)
            self.values["link"].setStyleSheet("")
            self.values["link"].style().unpolish(self.values["link"])
            self.values["link"].style().polish(self.values["link"])
        bad = bool((d.get("nv") or {}).get("CurrentMetaMode")) and display.TOKEN not in d["nv"]["CurrentMetaMode"]
        if bad != getattr(self, "_meta_bad", False):          # amber while the token is missing
            self._meta_bad = bad
            self.values["metamode"].setObjectName("warn" if bad else "")
            self.values["metamode"].setStyleSheet("")
            self.values["metamode"].style().unpolish(self.values["metamode"])
            self.values["metamode"].style().polish(self.values["metamode"])
        g = d.get("gsync")
        show_gsync = bool(g and g.get("supported", True))
        self.labels["gsync"].setVisible(show_gsync)
        self.values["gsync"].setVisible(show_gsync)
        warn = d.get("warnings") or []
        gsync_ok = show_gsync or "not supported" in (d.get("errors") or {}).get("gsync", "")
        known = d.get("compositor") is not None and gsync_ok and bool(d.get("outputs"))
        self.lag.setText("\n".join("⚠  " + w for w in warn) if warn else
                         NO_LAG if known else "Not everything could be read: see the lines below.")
        self.set_lag_look("warn" if warn else "ok" if known else "dim")
        self._sync_switches(d)
        self.updated.emit(d)
        self._listen()

    def _sync_switches(self, d):
        """The page's own switches (G-SYNC, compositor, driver) show the same reading."""
        if self.win is None or not hasattr(self.win, "widget_for"):
            return
        nv = d.get("nv") or {}
        now = {"gsync": d["gsync"]["on"] if d.get("gsync") else None, "compositor": d.get("compositor"),
               "nv.SyncToVBlank": None if nv.get("SyncToVBlank") is None else nv["SyncToVBlank"] == "1",
               "nv.AllowFlipping": None if nv.get("AllowFlipping") is None else nv["AllowFlipping"] == "1"}
        for key, on in now.items():
            iw = self.win.widget_for(key)
            if iw is None or on is None or iw.control is None or not hasattr(iw.control, "setChecked"):
                continue
            if iw.control.isChecked() != on:
                iw.control.setChecked(on)
                iw.value = on
                if iw.state is not None:
                    iw.state.setText("On" if on else "Off")

    def _item_changed(self, key, _ok):
        if key in SWITCH_KEYS:
            self.reread()

    def set_lag_look(self, name):
        if self.lag.objectName() != name:
            self.lag.setObjectName(name)
            self.lag.setStyleSheet("")
            self.lag.style().unpolish(self.lag)
            self.lag.style().polish(self.lag)

    # ---- one worker at a time
    def _kick(self):
        if self.busy:
            return
        if self.todo:
            tag, fn = self.todo.pop(0)
            self._start(Job(tag, fn))
        elif self.want_read:
            self.want_read = False
            self.reads += 1
            self._start(Job("read", display.read))
        else:
            self.settled.emit()

    def _start(self, job):
        self.busy = True
        _threads.add(job)
        job.done.connect(self._done)
        job.finished.connect(lambda job=job: _threads.discard(job))
        job.start()

    def _done(self, tag, result, error):
        self.busy = False
        if tag == "read":
            if error is None:
                self._show(result)
            else:
                self.lag.setText("The display could not be read: %s" % error)
                self.set_lag_look("err")
        else:
            self.after(tag, result, error)
            self.want_read = True                     # show what is REALLY set now
        self._kick()

    def after(self, tag, result, error):
        self.job_done.emit(tag, result, error)

    def run(self, tag, fn):
        """Queue a change (a tool call off the window's thread); job_done(tag, …) follows, then a re-read."""
        self.todo.append((tag, fn))
        self._kick()

    # ---- follow changes made elsewhere: by event, only while shown
    def reread(self):
        self.want_read = True
        self._kick()

    def _listen(self):
        if not self.isVisible():
            return
        if not self._screens:
            for s in QGuiApplication.screens():
                s.refreshRateChanged.connect(self._screen_changed)
                s.geometryChanged.connect(self._screen_changed)
                self._screens.append(s)
        if self.watch is None:
            cmd = display.compositor_watch_cmd()
            if cmd:
                proc = QProcess(self)
                self._live.append(proc)
                proc.finished.connect(lambda *_a, p=proc: self._watch_ended(p))
                proc.readyReadStandardOutput.connect(lambda p=proc: self._event(p))
                self.watch = proc
                proc.start(cmd[0], cmd[1:])

    def _screen_changed(self, *_a):
        try:
            if self.isVisible():
                self.reread()
        except RuntimeError:                          # the page is gone, the screen still signals
            pass

    def _event(self, proc):
        if proc is not self.watch:
            return
        text = bytes(proc.readAllStandardOutput()).decode("utf-8", "replace")
        if display.COMPOSITING[1] in text:
            self.reread()

    def _watch_ended(self, proc):
        if proc in self._live:
            self._live.remove(proc)
        if proc is self.watch:
            self.watch = None
        try:
            proc.deleteLater()
        except RuntimeError:
            pass

    def _stop_listening(self):
        proc, self.watch = self.watch, None
        if proc is not None:
            try:
                proc.finished.disconnect()
            except TypeError:
                pass
            if proc in self._live:
                self._live.remove(proc)
            proc.kill()
            proc.waitForFinished(500)
            proc.deleteLater()

    def showEvent(self, e):
        super().showEvent(e)
        self.reread()

    def hideEvent(self, e):
        self._stop_listening()
        super().hideEvent(e)

    def eventFilter(self, obj, e):
        if obj is self.win:
            t = e.type()
            if t == QEvent.Type.WindowActivate and self.isVisible():
                self.reread()
            elif t == QEvent.Type.Hide or (t == QEvent.Type.WindowStateChange and self.win.isMinimized()):
                self._stop_listening()
        return False


# ====================================================================== resolution and refresh rate
MODE_NOTE = ("Some monitors go black for a moment on a mode change (the cable link has to start again). If the "
             "screen stays black, wait: the previous mode comes back by itself after %d seconds. If it does not, "
             "switch the monitor off and on, or unplug its cable and plug it in again.")
MODE_STORED = ("Stored: the X server's state, set through the driver as a metamode (nvidia-settings -a CurrentMetaMode=…, "
               "always with AllowGSYNCCompatible=Off; never with xrandr)   ·   applied at once; lasts until log-off "
               "(the next login starts at the mode of the X configuration). Only refresh rates with a clean driver "
               "mode name (whole numbers) are offered; after a change the metamode is read back, and without the "
               "token the previous one is put back.")


class KeepDialog(QDialog):
    """"Keep these display settings?": Keep changes / Revert, reverting by itself at 0."""
    answered = pyqtSignal(str)        # "kept" or "revert", once

    def __init__(self, parent, seconds):
        super().__init__(parent)
        self.setWindowTitle("Display settings")
        self.setModal(True)
        self.left = int(seconds)
        self._done = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(10)
        q = QLabel("Keep these display settings?")
        q.setObjectName("header")
        lay.addWidget(q)
        self.count = QLabel("")
        lay.addWidget(self.count)
        row = QHBoxLayout()
        row.addStretch(1)
        self.keep, self.revert = QPushButton("Keep changes"), QPushButton("Revert")
        self.revert.setDefault(True)                  # Enter and Esc both go back: the safe side
        row.addWidget(self.keep)
        row.addWidget(self.revert)
        lay.addLayout(row)
        self.keep.clicked.connect(lambda: self.answer("kept"))
        self.revert.clicked.connect(lambda: self.answer("revert"))
        self.tick = QTimer(self)                      # the countdown; exists only while the question is open
        self.tick.setInterval(1000)
        self.tick.timeout.connect(self._second)
        self._text()
        self.tick.start()
        self.revert.setFocus()

    def _text(self):
        self.count.setText("Reverting to previous display settings in %d second%s." % (self.left, "" if self.left == 1 else "s"))

    def _second(self):
        self.left -= 1
        if self.left <= 0:
            self.answer("revert")
        else:
            self._text()

    def answer(self, word):
        if self._done:
            return
        self._done = True
        self.tick.stop()
        self.answered.emit(word)
        self.accept() if word == "kept" else self.reject()

    def reject(self):                                 # Esc, the close button
        if not self._done:
            self.answer("revert")
            return
        super().reject()


def find(combo, value):
    """Index of the entry whose data is `value` (Qt's own findData does not match a (w, h) pair)."""
    for i in range(combo.count()):
        d = combo.itemData(i)
        if (tuple(d) if isinstance(d, (list, tuple)) else d) == value:
            return i
    return -1


class ModeWidget(QWidget):
    """Display resolution and refresh rate from the real mode list; Apply asks to keep, else goes back."""

    def __init__(self, win, info):
        super().__init__()
        self.win, self.info = win, info
        self.output = None            # the chosen output (dict of display.outputs); the first one showing a picture
        self.out_name = None          # the display picked in "Select a display" (several monitors)
        self.exact = False            # the xrandr path (no NVIDIA driver): rates as xrandr lists them
        self.offer = {}               # (w, h) -> [R]: the pairs with a clean driver mode name
        self.folder = None            # the revert helper's state folder while a change waits for its answer
        self.dialog = None
        self._pending_mode = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 10)
        lay.setSpacing(5)
        self.which_label = QLabel("Select a display")
        self.which = controls.Combo()
        self.which.setObjectName("display-which")
        lay.addWidget(self.which_label)
        lay.addWidget(self.which, 0, Qt.AlignmentFlag.AlignLeft)
        self.which_label.hide()
        self.which.hide()
        lay.addWidget(QLabel("Display resolution"))
        self.size = controls.Combo()
        lay.addWidget(self.size, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addSpacing(8)
        lay.addWidget(QLabel("Refresh rate"))
        rate_row = QHBoxLayout()
        rate_row.setContentsMargins(0, 0, 0, 0)
        rate_row.setSpacing(8)
        self.rate = controls.Combo()
        self.dsc_pill = QLabel("(DSC)")
        self.dsc_pill.setObjectName("warn")
        self.dsc_pill.setToolTip("Display Stream Compression active on this display link")
        self.dsc_pill.hide()
        rate_row.addWidget(self.rate)
        rate_row.addWidget(self.dsc_pill)
        rate_row.addStretch(1)
        lay.addLayout(rate_row)
        lay.addSpacing(8)
        self.apply = QPushButton("Apply")
        lay.addWidget(self.apply, 0, Qt.AlignmentFlag.AlignLeft)
        for text, name in ((MODE_NOTE % display.KEEP_SECONDS, "dim"), (MODE_STORED, "stored")):
            lab = QLabel(text)
            lab.setObjectName(name)
            lab.setWordWrap(True)
            controls.selectable(lab)
            lay.addWidget(lab)
        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        self.msg.hide()
        lay.addWidget(self.msg)
        self.which.activated.connect(lambda _i: self._which_chosen())
        for c in (self.which, self.size, self.rate):
            c.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            c.installEventFilter(self)
        self.size.activated.connect(lambda _i: self._size_chosen())
        self.rate.activated.connect(lambda _i: self._buttons())
        self.apply.clicked.connect(self.apply_clicked)
        info.updated.connect(self.show_reading)
        info.job_done.connect(self._job_done)
        self._buttons()
        if info.data is not None:
            self.show_reading(info.data)

    def say(self, text, ok=False):
        self.msg.setObjectName("ok" if ok else "err")
        self.msg.setStyleSheet("")
        self.msg.style().unpolish(self.msg)
        self.msg.style().polish(self.msg)
        self.msg.setText(text)
        self.msg.setVisible(bool(text))

    def current(self):
        """(w, h, R) of the mode in force, when it is one this page can name; else None."""
        return display.current_mode(self.output, self.exact) if self.output else None

    def chosen(self):
        s, r = self.size.currentData(), self.rate.currentData()
        if not s or r is None:
            return None
        return (int(s[0]), int(s[1]), float(r) if self.exact else int(r))

    def _which_chosen(self):
        self.out_name = self.which.currentData()
        if self.info.data is not None:
            self.show_reading(self.info.data)

    def show_reading(self, d):
        if self.folder is not None or self.size.view().isVisible() or self.rate.view().isVisible():
            return                                     # a change waits for its answer / a list is open
        outs = d.get("outputs") or []
        lit = [o for o in outs if o.get("current")] or outs[:1]
        self.output = next((o for o in lit if o["output"] == self.out_name), lit[0] if lit else None)
        self.exact = d.get("backend") == "xrandr"
        self.which.clear()
        for o in lit:
            self.which.addItem("%s%s" % (o["name"] or o["output"], " (%s)" % o["output"] if o["name"] else ""), o["output"])
        if self.output is not None:
            self.which.setCurrentIndex(max(0, self.which.findData(self.output["output"])))
        self.which.setVisible(len(lit) > 1)
        self.which_label.setVisible(len(lit) > 1)
        cur = self.current()
        self.size.clear()
        self.offer = dict(display.offered(self.output, self.exact)) if self.output else {}
        if self.offer:
            best = next(iter(self.offer))
            for w, h in self.offer:
                self.size.addItem("%d × %d%s" % (w, h, " (Recommended)" if (w, h) == best else ""), (w, h))
            self.size.setCurrentIndex(max(0, find(self.size, (cur[0], cur[1]))) if cur else 0)
        self._fill_rates(cur[2] if cur else None)
        dsc = bool(((d or {}).get("link") or {}).get("dsc_active"))
        self.dsc_pill.setVisible(dsc)

    def _fill_rates(self, want=None):
        self.rate.clear()
        s = self.size.currentData()
        rs = self.offer.get((int(s[0]), int(s[1])), []) if s else []
        for r in rs:
            self.rate.addItem(display.rate_text(r), r)
        if rs:
            self.rate.setCurrentIndex(max(0, find(self.rate, want)) if want is not None else 0)
        self._buttons()

    def _size_chosen(self):
        self._fill_rates()                             # another resolution: its highest rate first
        self._buttons()

    def _buttons(self):
        ok = self.output is not None and self.output.get("current") is not None and self.folder is None
        self.size.setEnabled(ok)
        self.rate.setEnabled(ok)
        self.apply.setEnabled(ok and self.chosen() is not None and self.chosen() != self.current())

    # ---- the change
    def apply_clicked(self):
        new = self.chosen()
        if not new or new == self.current() or self.folder is not None or not self.output:
            return
        self.folder = ""                               # busy: no second change meanwhile
        self._buttons()
        self.say("")
        out = self.output["output"]
        self._pending_mode = (out, new[0], new[1], new[2])
        self.info.run("mode-set", lambda: display.guarded_set_mode(new, output=out))

    def _job_done(self, tag, result, error):
        if tag == "mode-set":
            if error is not None:
                self.folder = None
                self._pending_mode = None
                self.say(error)
                self._buttons()
                return
            self.folder = result
            self.dialog = KeepDialog(self.window(), display.KEEP_SECONDS)
            self.dialog.answered.connect(self._answered)
            self.dialog.open()
        elif tag == "mode-result":
            folder = self.folder
            pending = self._pending_mode
            self.folder = None
            self._pending_mode = None
            save_err = None
            if result == "kept":
                try:
                    if pending:
                        display.save_kept_mode(*pending, folder=folder)
                    else:
                        display.save_kept_mode(folder=folder)
                except (OSError, SetError, store.Missing) as e:
                    save_err = str(e)
            if result == "kept" and save_err:
                self.say("Kept for this session, but could not save for sign-in: %s" % save_err)
            else:
                self.say({"kept": "Saved: kept now and restored at every sign-in.", "reverted": "The previous mode is back."}.get(
                    result, "The previous mode could not be put back (%s): %s." % (result or "no answer from the helper", display.BLACK_FIX)),
                    ok=result in ("kept", "reverted"))
            self._buttons()
            if self.win is not None and hasattr(self.win, "changed"):
                self.win.changed.emit("display-mode", result == "kept")

    def _answered(self, word):
        folder, self.dialog = self.folder, None
        display.guard_answer(folder, word)
        self.info.run("mode-result", lambda: display.guard_result(folder))

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.Wheel and not obj.hasFocus():      # the wheel scrolls the page, never a value
            e.ignore()
            return True
        return False


# ====================================================================== the same choice on the Display page
class ModeSource(QWidget):
    """What ModeWidget needs from a page (updated, job_done, data, run) without the Advanced page's readout:
    reads only the monitor's modes (xrandr), when shown, on window focus and after each change."""
    settled = pyqtSignal()
    updated = pyqtSignal(object)
    job_done = pyqtSignal(str, object, object)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.busy, self.want_read, self.todo, self.data, self.reads = False, False, [], None, 0
        if win is not None:
            win.installEventFilter(self)

    @staticmethod
    def read():
        d = {"errors": {}}
        d["backend"] = display.backend()
        try:
            d["outputs"] = display.outputs()
        except store.Missing as e:
            d["outputs"], d["errors"]["outputs"] = [], str(e)
        nv = {}
        try:
            if d["backend"] != "xrandr":
                out = d["outputs"][0]["output"] if d["outputs"] else None
                if out:
                    for attr in ("CurrentColorSpace", "ColorRange", "Dithering", "CurrentDitheringDepth"):
                        nv[attr] = display.nv_query("[dpy:%s]/%s" % (out, attr))
        except Exception:
            pass
        d["nv"] = nv
        try:
            import displaylink
            d["link"] = displaylink.inspect(d.get("outputs"), nv)
        except Exception:
            d["link"] = {}
        return d

    def _kick(self):
        if self.busy:
            return
        if self.todo:
            tag, fn = self.todo.pop(0)
            self._start(Job(tag, fn))
        elif self.want_read:
            self.want_read = False
            self.reads += 1
            self._start(Job("read", self.read))
        else:
            self.settled.emit()

    def _start(self, job):
        self.busy = True
        _threads.add(job)
        job.done.connect(self._done)
        job.finished.connect(lambda job=job: _threads.discard(job))
        job.start()

    def _done(self, tag, result, error):
        self.busy = False
        if tag == "read":
            if error is None:
                self.data = result
                self.updated.emit(result)
        else:
            self.job_done.emit(tag, result, error)
            self.want_read = True
        self._kick()

    def run(self, tag, fn):
        self.todo.append((tag, fn))
        self._kick()

    def reread(self):
        self.want_read = True
        self._kick()

    def eventFilter(self, obj, e):
        if obj is self.win and e.type() == QEvent.Type.WindowActivate and self.parent() is not None \
                and self.parent().isVisible():
            self.reread()
        return False


class DisplayModeBlock(QWidget):
    """Display > "Display resolution" and "Refresh rate": the Advanced page's ModeWidget (same guard, same
    Keep these display settings? question) on its own small reader, plus read-only Cable & Link Health badge (M-89)."""

    def __init__(self, win):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.source = ModeSource(win)
        self.source.setParent(self)
        self.source.hide()
        self.mode = ModeWidget(win, self.source)
        lay.addWidget(self.mode)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.link_badge = QLabel("Probing link...")
        self.link_badge.setObjectName("dim")
        self.link_summary = QLabel("")
        self.link_summary.setObjectName("dim")
        self.link_summary.setWordWrap(True)
        self.link_inspect = QPushButton("Inspect link")
        self.link_inspect.setObjectName("link")
        self.link_inspect.setCursor(Qt.CursorShape.PointingHandCursor)
        self.link_inspect.clicked.connect(lambda: win.open_page("advanced-display") if win and hasattr(win, "open_page") else None)
        row.addWidget(self.link_badge)
        row.addWidget(self.link_summary, 1)
        row.addWidget(self.link_inspect)
        lay.addLayout(row)
        self.source.updated.connect(self._update_link)
        self.source.reread()

    def _update_link(self, d):
        lk = (d or {}).get("link") or {}
        badge = lk.get("badge")
        if not badge:
            self.link_badge.setText("Link: unavailable")
            self.link_summary.setText("")
            return
        tone = lk.get("tone") or "dim"
        self.link_badge.setText(badge)
        self.link_badge.setObjectName(tone)
        self.link_badge.setStyleSheet("")
        self.link_badge.style().unpolish(self.link_badge)
        self.link_badge.style().polish(self.link_badge)
        summary = lk.get("summary") or ""
        if lk.get("dither_depth"):
            summary += " · " + lk["dither_depth"]
        self.link_summary.setText(summary)
        self.link_summary.setToolTip("\n".join("%s: %s" % kv for kv in lk.get("details") or []))

    def showEvent(self, e):
        super().showEvent(e)
        self.source.reread()
