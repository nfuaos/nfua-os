"""The per-program rules of the Start logo (patterns.py): which rule wins, live.

  LogoRules(bar)   reads logo-patterns.json at start and whenever it changes (a Gio monitor on its
                   folder: inotify, no polling), follows the windows (Wnck: opened / closed / the
                   active one changed; nothing runs while nothing changes) and puts the winning
                   rule's pattern on the logo (the engine's "rule" layer, priority 60) and its glow
                   on the button (taskbar.glow_spec). A bad file: the last good one stays, the
                   reason is in --status (start.logo.patterns).
"""
import os

import gi
gi.require_version("Wnck", "3.0")
from gi.repository import Gio, GLib, Wnck   # noqa: E402

import patterns   # noqa: E402


class LogoRules:
    def __init__(self, bar, log):
        self.bar, self.log = bar, log
        self.data = {"patterns": {}, "rules": []}
        self.error = None
        self.win = None                 # (rule index, pattern id) winning now, or None
        self.loads = 0
        self.checks = 0
        self._timer = 0
        self._mon = None
        self._sigs = []
        self.file = patterns.path()
        folder = os.path.dirname(self.file)
        try:
            os.makedirs(folder, exist_ok=True)          # (so the folder can be watched: no polling for a missing one)
        except OSError:
            pass
        try:
            self._mon = Gio.File.new_for_path(folder).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
            self._mon.connect("changed", self._file_changed)
        except GLib.Error as e:
            self.log("logo patterns: cannot watch %s: %s" % (folder, e.message))
        self._load()
        self.screen = Wnck.Screen.get_default()
        for sig in ("window-opened", "window-closed", "active-window-changed"):
            self._sigs.append(self.screen.connect(sig, lambda *_a: self.soon()))
        self.soon()

    def stop(self):
        for s in self._sigs:
            self.screen.disconnect(s)
        self._sigs = []
        if self._mon is not None:
            self._mon.cancel()
            self._mon = None
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def _file_changed(self, _m, f, other, event):
        names = {os.path.basename(x.get_path() or "") for x in (f, other) if x is not None}
        if os.path.basename(self.file) not in names:
            return
        if event in (Gio.FileMonitorEvent.CHANGED,):
            return                                   # wait for "done" / the rename of an atomic write
        GLib.timeout_add(120, lambda: self._load() or self.soon() or False)

    def _load(self):
        data, err = patterns.read(self.file)
        self.loads += 1
        if err is None:
            self.data, self.error = data, None
            self.log("logo patterns: %d patterns, %d rules" % (len(data["patterns"]), len(data["rules"])))
        else:
            self.error = err
            self.log("logo patterns: the file is refused, the last good one stays: %s" % err.replace("\n", "; "))

    def soon(self):
        if not self._timer:
            self._timer = GLib.timeout_add(80, self._check)

    def programs(self):
        """What the rules can match: one entry per window (its program, focused or not)."""
        active = self.screen.get_active_window()
        out = []
        for w in self.screen.get_windows():
            if w.get_window_type() not in (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG):
                continue
            out.append(patterns.program_of(w.get_pid(), w.get_class_group_name(), w.get_class_instance_name(),
                                           active is not None and w.get_xid() == active.get_xid()))
        return out

    def _check(self):
        self._timer = 0
        self.checks += 1
        win = patterns.winner(self.data, self.programs()) if self.data["rules"] else None
        import json
        key = (win, json.dumps(patterns.pattern(self.data, win[1]), sort_keys=True) if win else None)
        if key != getattr(self, "_key", None):       # another rule, or the same rule's pattern edited
            self._key = key
            self.win = win
            self.log("logo rule: %s" % ("rule %d -> %s" % (win[0] + 1, win[1]) if win else "none"))
            self.bar.rule_changed()
        return False

    def pattern(self):
        """The winning rule's pattern (checked), or None."""
        return patterns.pattern(self.data, self.win[1]) if self.win else None

    def state(self):
        p = self.pattern()
        return {"file": self.file, "error": self.error, "patterns": sorted(self.data["patterns"]),
                "rules": len(self.data["rules"]), "winner": ({"rule": self.win[0] + 1, "pattern": self.win[1]}
                                                            if self.win else None),
                "glow": p.get("glow") if p else None, "loads": self.loads, "checks": self.checks}
