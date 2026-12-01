"""Wallpaper slideshow (2026-11-19): a folder of pictures, a new one every N minutes, in name
order or shuffled, drawn in the background's fit (`wallpaper.style`).

Keys (config.json; Settings > Personalisation > Background writes them, `--set` too):
    wallpaper.mode                   "" (picture when wallpaper.image is set, else colour) |
                                     "picture" | "color" | "slideshow"
    wallpaper.slideshow.folder       the folder ("" = none: the plain colour shows)
    wallpaper.slideshow.interval_min 1 ... 1440 (choices: 1, 10, 30, 60, 360, 1440)
    wallpaper.slideshow.shuffle      true = random order (every picture once per round)

The picture shown and when it came are kept in `<config dir>/slideshow.json` (not in
config.json, so a change of picture is not a settings change), so a restart goes on where it
was.  While the active window is full screen (a game, a video) the change waits and is
looked at again every 30 s; nothing is read or drawn meanwhile.  No crossfade: the new
picture replaces the old one once it is decoded (no compositor on this desktop).
"""
import json
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import wire  # noqa: E402
wire.setup()

from PyQt6.QtCore import QObject, QTimer, pyqtSignal  # noqa: E402

import config as C  # noqa: E402

STATE = os.path.join(C.CONFIG_DIR, "slideshow.json")
PICTURE_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff", ".jxl", ".avif", ".heic")
MAX_PICTURES = 5000
MAX_DEPTH = 3                 # subfolders looked into
FULLSCREEN_RETRY_S = 30
MODES = ("", "picture", "color", "slideshow")


def mode_of(wp):
    """The background in force: picture, color or slideshow."""
    m = wp.get("mode") or ""
    if m in ("picture", "color", "slideshow"):
        return m
    return "picture" if wp.get("image") else "color"


def selected_pictures(wp):
    """Selected picture paths for selected-pictures rotation (normalized, deduplicated)."""
    ss = wp.get("slideshow") if isinstance(wp.get("slideshow"), dict) else {}
    raw = ss.get("pictures")
    if not isinstance(raw, list):
        return []
    out, seen = [], set()
    for p in raw:
        if not isinstance(p, str):
            continue
        t = os.path.expanduser(p.strip())
        if t and t not in seen and len(out) < MAX_PICTURES:
            seen.add(t)
            out.append(t)
    return out


def settings_of(wp):
    """The slideshow's own settings, checked (bad values = the defaults)."""
    ss = wp.get("slideshow") if isinstance(wp.get("slideshow"), dict) else {}
    folder = ss.get("folder") if isinstance(ss.get("folder"), str) else ""
    try:
        minutes = int(ss.get("interval_min", 30))
    except (TypeError, ValueError):
        minutes = 30
    out = {"folder": os.path.expanduser(folder.strip()) if folder else "",
           "interval_min": min(max(minutes, 1), 1440), "shuffle": ss.get("shuffle") is True}
    pics = selected_pictures(wp)
    if pics:
        out["pictures"] = pics
    src = ss.get("source")
    if src in ("folder", "pictures"):
        out["source"] = src
    return out


def source_pictures(cfg):
    """Pictures to cycle through for `cfg` (either selected pictures or folder scan)."""
    if not cfg:
        return []
    pics = cfg.get("pictures") or []
    src = cfg.get("source") or ""
    if src == "pictures" or (pics and not cfg.get("folder")):
        return [p for p in pics if os.path.isfile(p)]
    if src == "folder" or cfg.get("folder"):
        return pictures(cfg.get("folder", ""))
    return [p for p in pics if os.path.isfile(p)]


def pictures(folder):
    """Picture files in the folder and its subfolders (MAX_DEPTH), sorted by name; hidden
    files and folders left out; links followed only to files."""
    out = []

    def walk(d, depth):
        try:
            names = sorted(os.listdir(d), key=str.lower)
        except OSError:
            return
        subs = []
        for n in names:
            if n.startswith(".") or len(out) >= MAX_PICTURES:
                continue
            p = os.path.join(d, n)
            if os.path.isdir(p):
                if depth < MAX_DEPTH and not os.path.islink(p):
                    subs.append(p)
            elif n.lower().endswith(PICTURE_EXT) and os.path.isfile(p):
                out.append(p)
        for s in subs:
            walk(s, depth + 1)
    if folder and os.path.isdir(folder):
        walk(folder, 0)
    return out


def fullscreen_on_top():
    """True when Game Mode is active or the active window is full screen / covers a monitor."""
    try:
        from nfua_common import gameactive
        return bool(gameactive.is_game_in_front())
    except ImportError:
        pass
    if not os.environ.get("DISPLAY"):
        return False
    try:
        from nfua_common import x11
        xw = x11.cached_wins()
        if xw is None or not xw.ok:
            return False
        act = xw.active_window()
        if not act:
            return False
        return xw.atom("_NET_WM_STATE_FULLSCREEN") in xw.cardinals(act, "_NET_WM_STATE")
    except Exception:
        return False


class Slideshow(QObject):
    """Owns the timer; `changed(path)` asks the desktop to draw that picture ("" = none)."""
    changed = pyqtSignal(str)

    def __init__(self, parent=None, state_path=None, clock=time.time, fullscreen=fullscreen_on_top):
        super().__init__(parent)
        self.state_path = state_path or STATE
        self.clock, self.fullscreen = clock, fullscreen
        self.cfg = None                    # settings_of(...) in force, None = off
        self.current = ""
        self.order = []                    # this round's order (shuffle)
        self.waiting_fullscreen = False
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self._due)

    # ------------------------------------------------------------------ state file
    def _read_state(self):
        try:
            with open(self.state_path, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write_state(self, shown_at):
        try:
            data = {"folder": self.cfg["folder"], "current": self.current,
                    "shown_at": shown_at, "order": self.order[:MAX_PICTURES]}
            if self.cfg.get("pictures"):
                data["pictures"] = list(self.cfg["pictures"])
            if self.cfg.get("source"):
                data["source"] = self.cfg["source"]
            C.write_json(self.state_path, data)
        except OSError:
            pass

    # ------------------------------------------------------------------ control
    def apply(self, wp):
        """The settings changed (or were loaded): start, stop or re-time the slideshow."""
        on = mode_of(wp) == "slideshow"
        new = settings_of(wp) if on else None
        if new == self.cfg:
            return
        old, self.cfg = self.cfg, new
        if new is None:
            self.timer.stop()
            self.waiting_fullscreen = False
            if old is not None:
                self.current = ""
            return
        st = self._read_state()
        same_source = (old is not None and old.get("folder") == new.get("folder")
                       and old.get("pictures") == new.get("pictures")
                       and old.get("source") == new.get("source"))
        if not same_source or old["shuffle"] != new["shuffle"]:
            pics = source_pictures(new)
            st_same = (st.get("folder", "") == new.get("folder", "")
                       and (st.get("pictures") or None) == new.get("pictures")
                       and (st.get("source") or None) == new.get("source"))
            keep = st_same and st.get("current") in pics
            if same_source and self.current in pics:
                keep, st = True, dict(st, current=self.current)
            if old is None or old["shuffle"] != new["shuffle"]:
                self.order = [p for p in st.get("order", []) if p in pics] if (keep and new["shuffle"]) else []
            if keep:
                self.current = st["current"]
                self.changed.emit(self.current)
                self._schedule(float(st.get("shown_at") or 0))
                return
            self.current = ""
            self.next()
            return
        self._schedule(float(st.get("shown_at") or self.clock()))      # only the interval changed

    def _schedule(self, shown_at):
        due = shown_at + self.cfg["interval_min"] * 60 - self.clock()
        self.timer.start(int(min(max(due, 1.0), 86400.0) * 1000))

    def _due(self):
        if self.cfg is None:
            return
        if self.fullscreen():
            self.waiting_fullscreen = True
            self.timer.start(FULLSCREEN_RETRY_S * 1000)
            return
        self.waiting_fullscreen = False
        self.next()

    def next(self):
        """Show the next picture now (also the menu's "Next desktop background")."""
        if self.cfg is None:
            return None
        pics = source_pictures(self.cfg)
        if not pics:
            self.current = ""
            self.changed.emit("")
            self.timer.start(self.cfg["interval_min"] * 60 * 1000)    # a folder may fill later
            return None
        if self.cfg["shuffle"]:
            self.order = [p for p in self.order if p in pics]
            if not self.order:
                self.order = pics[:]
                random.shuffle(self.order)
                if len(self.order) > 1 and self.order[0] == self.current:
                    self.order.append(self.order.pop(0))           # never the same one twice in a row
            nxt = self.order.pop(0)
        else:
            i = pics.index(self.current) + 1 if self.current in pics else 0
            if self.current and self.current not in pics:          # gone: the one after it by name
                i = next((k for k, p in enumerate(pics) if p.lower() > self.current.lower()), 0)
            nxt = pics[i % len(pics)]
        self.current = nxt
        now = self.clock()
        self._write_state(now)
        self.changed.emit(nxt)
        self._schedule(now)
        return nxt

    def status(self):
        if self.cfg is None:
            return None
        rem = self.timer.remainingTime() if self.timer.isActive() else -1
        return dict(self.cfg, current=self.current, next_in_s=round(rem / 1000) if rem >= 0 else None,
                    waiting_fullscreen=self.waiting_fullscreen)
