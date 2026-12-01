"""The holder of the timers (Qt, no window needed): it saves, publishes, wakes at the next end,
rings, notifies and quits when nothing is armed or ringing and no window is open.

One process is both the holder and (when asked) the window: `run.py --service` starts it
without a window, `run.py` with one. Every change goes through `Holder.do(op)`, the same path
for the command socket (the CLI, Voice Commands) and the window's buttons.
"""
import json
import math
import os

from PyQt6.QtCore import QMetaType, QObject, QProcess, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import QDBusArgument, QDBusConnection, QDBusMessage

from . import DISPLAY_NAME, durations, engine, outputs, store

MUTATING = {"timer", "stopwatch", "focus", "cancel", "timer_action", "alarm", "alarm_action", "stop"}
QUIT_GRACE_MS = 1500
_INTERNAL = object()


def test_clock():
    """The injected clock of a test (a file with the time), honoured only inside a harness."""
    p = os.environ.get("NFUA_CLOCK_TEST_CLOCK")
    if p and outputs.in_harness():
        return engine.FileClock(p)
    return None


def focus_hold_targets():
    """(service, path, interface) of the Notification Center, the new name first, then the old."""
    out = []
    try:
        from nfua_common import dbus as ndbus
        out.append((ndbus.bus_name("ActionCenter"), ndbus.object_path("ActionCenter"), ndbus.interface("ActionCenter")))
    except Exception:
        pass
    out.append(("net.local.ActionCenter", "/ActionCenter", "net.local.ActionCenter"))
    return out


class FocusHold:
    """Do not disturb while focusing. First choice: a HOLD on the Notification Center
    (HoldFocusAssist(s who) -> u / ReleaseFocusAssist(u)), made on THIS process's own bus
    connection: the user's own setting is never written, and if Clock ends or crashes the hold
    goes with its bus name. Fallback when no target has the method: its command
    `--set focus_assist=+MIN` / `=off` (outputs.dnd)."""
    WHO = "Clock focus"
    TIMEOUT_MS = 3000

    def __init__(self, bus=None, targets=None):
        self.bus = bus
        self.targets = targets
        self.how = None            # None | ("hold", service, path, iface, cookie) | ("set",)

    @property
    def on(self):
        return self.how is not None

    def _bus(self):
        if self.bus is None:
            self.bus = QDBusConnection.sessionBus()
        return self.bus

    def _call(self, target, method, args):
        service, path, iface = target
        m = QDBusMessage.createMethodCall(service, path, iface, method)
        m.setArguments(args)
        return self._bus().call(m, timeout=self.TIMEOUT_MS)

    def hold(self, minutes):
        """Turn it on; returns how ("hold" or "set"), or None when nothing worked."""
        if self.how:
            return self.how[0]
        bus = self._bus()
        if bus.isConnected():
            for target in (self.targets if self.targets is not None else focus_hold_targets()):
                r = self._call(target, "HoldFocusAssist", [self.WHO])
                if r.type() == QDBusMessage.MessageType.ReplyMessage and r.arguments():
                    self.how = ("hold",) + tuple(target) + (int(r.arguments()[0]),)
                    return "hold"
        if outputs.dnd(minutes):
            self.how = ("set",)
            return "set"
        return None

    def release(self):
        how, self.how = self.how, None
        if not how:
            return None
        if how[0] == "hold":
            cookie = QDBusArgument()
            cookie.add(how[4], QMetaType.Type.UInt.value)
            self._call(how[1:4], "ReleaseFocusAssist", [cookie])
            return "hold"
        outputs.dnd(None)
        return "set"


class Holder(QObject):
    changed = pyqtSignal()
    show_requested = pyqtSignal(str)

    def __init__(self, clock=None, parent=None):
        super().__init__(parent)
        self.clock = clock or test_clock() or engine.SystemClock()
        self.eng = store.make_engine(self.clock)
        self.window_open = lambda: False
        self.quit_fn = None
        self.notes = {}             # notification id -> (kind, ref)
        self.note_of = {}           # (kind, ref) -> notification id
        self.alarm_ring = {}        # alarm id -> {"id", "label", "at"}: rang, not yet stopped / snoozed
        self.dnd = FocusHold()
        self.sound_left = 0
        self.player = None
        self.log = []               # what happened (tests, --status)
        self.wake_at = None
        self.wake = QTimer(self)
        self.wake.setSingleShot(True)
        self.wake.timeout.connect(self.tick)
        self.gap = QTimer(self)
        self.gap.setSingleShot(True)
        self.gap.timeout.connect(self._play_once)
        self.quit_check = QTimer(self)
        self.quit_check.setSingleShot(True)
        self.quit_check.timeout.connect(self._maybe_quit_now)
        bus = QDBusConnection.sessionBus()
        if bus.isConnected():
            for name in ("ActionInvoked", "NotificationClosed"):
                bus.connect("", "/org/freedesktop/Notifications", "org.freedesktop.Notifications",
                            name, self._on_signal)
        # anything that ended while nobody held it is reported as missed
        missed = self.eng.due(missed_before=self.eng.now())
        for ev in missed:
            self.alert(ev)
        self.after_change()

    # ---- the one way in --------------------------------------------------------------------
    def do(self, op, pid=_INTERNAL):
        """Carry out one operation (dict with "op"); returns a JSON-able result or raises
        engine.Refused / ValueError with the reason."""
        kind = op.get("op")
        if kind in MUTATING:
            why = outputs.gate() or (None if pid is _INTERNAL else outputs.peer_gate(pid))
            if why:
                raise engine.Refused(why)
        e = self.eng
        if kind == "list":
            return e.snapshot()
        if kind == "timer":
            t = e.add_timer(op.get("length"), op.get("label"), start=not op.get("paused"))
            res = e.item("timer", t, e.now())
        elif kind == "timer_action":
            what, ref = op.get("what"), op.get("ref")
            if what == "pause":
                t = e.pause(ref)
            elif what == "resume":
                t = e.resume(ref)
            elif what == "plus":
                t = e.plus(ref, int(op.get("seconds") or 60))
            elif what == "reset":
                t = e.reset(ref)
            elif what == "restart":
                t = e.restart(ref)
            elif what == "snooze":
                t = e.snooze(ref, 60 * int(op.get("minutes") or store.settings()["snooze_minutes"]))
            elif what == "dismiss":
                t = e.dismiss(ref)
            elif what == "remove":
                t = e.remove(ref)
            else:
                raise engine.Refused("unknown timer action %r" % what)
            if what != "plus" or t["state"] != "running":
                self.silence(("timer", t["id"]))
            res = e.item("timer", t, e.now())
        elif kind == "stopwatch":
            res = e.sw(op.get("what"))
        elif kind == "focus":
            what = op.get("what")
            fn = {"start": e.focus_start, "stop": e.focus_stop, "pause": e.focus_pause,
                  "resume": e.focus_resume, "skip": e.focus_skip}.get(what)
            if fn is None:
                raise engine.Refused("focus: start, stop, pause, resume or skip")
            res = fn()
            self.silence(("focus", "focus"))
        elif kind == "stop":
            res = self.stop(op.get("ref"))
        elif kind == "cancel":
            res = e.cancel(op.get("ref"))
            self.silence(None)
        elif kind == "alarm":
            a = e.add_alarm(op.get("time"), op.get("label"), op.get("days"))
            res = dict(a)
        elif kind == "alarm_action":
            what, ref = op.get("what"), op.get("ref")
            if what in ("on", "off"):
                a = e.alarm_switch(ref, what == "on")
            elif what == "remove":
                a = e.alarm_remove(ref)
            elif what in ("stop", "snooze"):
                a = e.alarm(ref)
                if what == "snooze":
                    mins = int(op.get("minutes") or store.settings()["snooze_minutes"])
                    t = e.add_timer(60 * mins, "%s (snoozed)" % a["label"])
                    res = {"alarm": dict(a), "snoozed": e.item("timer", t, e.now())}
            else:
                raise engine.Refused("alarm: on, off, remove, stop or snooze")
            self.silence(("alarm", a["id"]))
            self.alarm_ring.pop(a["id"], None)
            if what != "snooze":
                res = dict(a)
        else:
            raise engine.Refused("unknown operation %r" % kind)
        self.after_change()
        return res

    def stop(self, ref=None):
        """Stop: silence at once, close the notification(s) and end the item. No name / "all":
        everything ringing (finished timers are dismissed, the sound stops). A timer by name:
        a finished one is dismissed, a running or paused one is removed. "focus": the focus
        session stops. An alarm by name: its ringing stops (it is already set to its next day,
        or off when it rang once)."""
        e = self.eng
        sounding = self.ringing_sound() or bool(self.note_of)
        if ref in (None, "", "all"):
            ring = e.ringing()
            for t in ring:
                e.dismiss(t["id"])
            alarms = list(self.alarm_ring.values())
            if not ring and not sounding and not alarms:
                raise engine.Refused("nothing is ringing")
            self.silence(None)
            self.alarm_ring.clear()
            return {"stopped": [t["label"] for t in ring] + [a["label"] for a in alarms], "silenced": True}
        if str(ref).lower() in ("focus", "pomodoro"):
            had = e.focus["state"] != "idle"
            e.focus_stop()
            if not had and ("focus", "focus") not in self.note_of:
                raise engine.Refused("no focus session is running")
            self.silence(("focus", "focus"))
            return {"stopped": ["focus"], "silenced": True}
        try:
            t = e.timer(ref)
        except engine.Refused:
            a = e.alarm(ref)                       # raises "no alarm called ..." when unknown too
            self.silence(("alarm", a["id"]))
            self.alarm_ring.pop(a["id"], None)
            return {"stopped": [a["label"]], "silenced": True}
        if t["state"] == "done":
            e.dismiss(t["id"])
        else:
            e.remove(t["id"])
        self.silence(("timer", t["id"]))
        return {"stopped": [t["label"]], "silenced": True}

    def try_do(self, op, pid=_INTERNAL):
        """(True, result) or (False, reason) for callers that show the reason."""
        try:
            return True, self.do(op, pid)
        except (engine.Refused, ValueError) as ex:
            return False, str(ex)

    def ringing_alarms(self, now=None):
        """Alarms that rang and were not stopped or snoozed yet, for at most RING_KEEP (oldest first)."""
        now = self.eng.now() if now is None else now
        for k in [k for k, a in self.alarm_ring.items() if (a["at"] or 0) <= now - engine.RING_KEEP]:
            self.alarm_ring.pop(k, None)
        return sorted(self.alarm_ring.values(), key=lambda a: a["at"] or 0)

    # ---- time passing --------------------------------------------------------------------
    def tick(self):
        for ev in self.eng.due():
            self.alert(ev)
        self.after_change()

    def after_change(self):
        store.save_state(self.eng)
        store.publish(self.eng, logo=store.settings()["logo_progress"])
        self.sync_dnd()
        self.arm()
        self.changed.emit()
        self.maybe_quit()

    def arm(self):
        # the next end OR the end of the ringing time of a finished timer: without the second a
        # holder whose timers rang and were never dismissed stayed forever (found 2026-11-19)
        dl = self.eng.next_wake()
        ends = [(a["at"] or 0) + engine.RING_KEEP for a in self.ringing_alarms()]
        if ends:                                 # a rung alarm leaves the Alarm tab when its time is over
            dl = min([x for x in (dl,) if x is not None] + ends)
        self.wake_at = dl
        if dl is None:
            self.wake.stop()
            return
        ms = (dl - self.eng.now()) * 1000.0 + 5
        self.wake.start(int(max(0, min(60_000, ms))))     # at most a minute: clock changes are caught

    # ---- ending: sound + notification ---------------------------------------------------
    def alert(self, ev):
        self.log.append(dict(ev))
        if outputs.gate():
            return
        opts = store.settings()
        when = ev.get("at")
        from nfua_common import fmt
        at = fmt.time(when) if when else ""
        if ev["kind"] == "timer":
            summary = "%s is done" % ev["label"]
            body = ("Ended at %s while Clock was not running." % at) if ev["missed"] else \
                "%s is up." % durations.human(ev["total"])
            actions = [("stop", "Stop"), ("snooze", "Snooze %d min" % opts["snooze_minutes"]),
                       ("restart", "Restart"), ("default", "Open")]
            key = ("timer", ev["id"])
        elif ev["kind"] == "focus":
            summary = "%s is over" % ev["label"]
            body = "Next: %s." % ev["next_name"]
            if ev["missed"]:
                body = "Ended at %s while Clock was not running. %s" % (at, body)
            actions = [("stop", "Stop")]
            if ev.get("waiting"):
                actions.append(("start", "Start %s" % ev["next_name"].lower()))
            actions.append(("default", "Open"))
            key = ("focus", "focus")
        else:
            summary = ev["label"]
            body = ("Alarm at %s (missed while Clock was not running)." % at) if ev["missed"] else "Alarm at %s." % at
            actions = [("stop", "Stop"), ("snooze", "Snooze %d min" % opts["snooze_minutes"]), ("default", "Open")]
            key = ("alarm", ev["id"])
            # the Alarm tab shows it with Stop / Snooze until one is pressed (or RING_KEEP passes)
            self.alarm_ring[ev["id"]] = {"id": ev["id"], "label": ev["label"], "at": ev["at"],
                                         "missed": ev["missed"]}
        if not ev["missed"] or ev["kind"] != "focus":
            self.ring(opts)
        if opts["notify"]:
            old = self.note_of.get(key, 0)
            nid = outputs.notify(summary, body, actions, urgency=2 if ev["kind"] != "focus" else 1, replaces=old)
            if nid:
                self.notes[nid] = key
                self.note_of[key] = nid
            self.log[-1]["notification"] = nid

    def ring(self, opts=None):
        opts = opts or store.settings()
        path = outputs.find_sound(opts["sound"])
        if not path:
            return
        self.sound_path = path
        self.sound_left = int(opts["sound_repeat"])
        if self.player is None or self.player.state() == QProcess.ProcessState.NotRunning:
            self._play_once()

    def _play_once(self):
        if self.sound_left <= 0 or outputs.gate():
            return
        argv = outputs.player_argv(self.sound_path)
        if not argv:
            self.sound_left = 0
            return
        self.sound_left -= 1
        p = QProcess(self)
        p.finished.connect(lambda *_: self._played(p))
        p.errorOccurred.connect(lambda *_: self._played(p))
        self.player = p
        p.start(argv[0], argv[1:])

    def _played(self, p):
        if self.player is not p:
            return
        self.player = None
        p.deleteLater()
        if self.sound_left > 0:
            self.gap.start(1200)
        else:
            self.maybe_quit()

    def ringing_sound(self):
        return self.sound_left > 0 or self.player is not None

    def stop_player(self):
        """End the sound only (the process is ending): no repeat, the player killed and reaped;
        the notifications and the rung timers stay as they are."""
        self.sound_left = 0
        self.gap.stop()
        if self.player is not None:
            p, self.player = self.player, None
            p.kill()
            p.waitForFinished(500)

    def silence(self, key=None):
        """Stop the sound; close the notification of KEY (None: all)."""
        self.sound_left = 0
        self.gap.stop()
        if self.player is not None:
            p, self.player = self.player, None
            p.kill()
            p.waitForFinished(500)
            p.deleteLater()
        keys = [key] if key else list(self.note_of)
        for k in keys:
            nid = self.note_of.pop(k, 0)
            if nid:
                self.notes.pop(nid, None)
                outputs.close_notification(nid)

    @pyqtSlot(QDBusMessage)
    def _on_signal(self, msg):
        args = msg.arguments()
        name = msg.member()
        if not args:
            return
        nid = int(args[0])
        key = self.notes.get(nid)
        if key is None:
            return
        if name == "NotificationClosed":
            self.notes.pop(nid, None)
            if self.note_of.get(key) == nid:
                self.note_of.pop(key, None)
            reason = int(args[1]) if len(args) > 1 else 0
            if reason == 2:                      # closed by the user
                self.silence(None if len(self.note_of) <= 1 else key)
                if key[0] == "timer":
                    self.try_do({"op": "timer_action", "what": "dismiss", "ref": key[1]})
                elif key[0] == "alarm":
                    self.alarm_ring.pop(key[1], None)
                    self.changed.emit()
            self.maybe_quit()
            return
        action = str(args[1]) if len(args) > 1 else ""
        self.log.append({"action": action, "notification": nid, "key": list(key)})
        kind, ref = key
        self.silence(key)                        # any action: the sound stops at once
        if action == "stop":
            if kind == "timer":
                self.try_do({"op": "timer_action", "what": "dismiss", "ref": ref})
            elif kind == "focus":
                self.try_do({"op": "focus", "what": "stop"})
            elif kind == "alarm":
                self.alarm_ring.pop(ref, None)
            self.after_change()
        elif action == "default":
            if kind == "timer":
                self.try_do({"op": "timer_action", "what": "dismiss", "ref": ref})
            self.show_requested.emit({"timer": "timer", "focus": "focus", "alarm": "alarm"}[kind])
        elif action == "snooze" and kind == "timer":
            self.try_do({"op": "timer_action", "what": "snooze", "ref": ref})
        elif action == "snooze" and kind == "alarm":
            if any(x["id"] == ref for x in self.eng.alarms):
                self.try_do({"op": "alarm_action", "what": "snooze", "ref": ref})
            else:                                # removed meanwhile: a plain snooze timer
                self.alarm_ring.pop(ref, None)
                self.try_do({"op": "timer", "length": "%dm" % store.settings()["snooze_minutes"],
                             "label": "Alarm (snoozed)"})
        elif action == "restart" and kind == "timer":
            self.try_do({"op": "timer_action", "what": "restart", "ref": ref})
        elif action == "start" and kind == "focus":
            self.try_do({"op": "focus", "what": "start"})

    # ---- Do not disturb while focusing ------------------------------------------------------
    def sync_dnd(self):
        f = self.eng.focus
        want = (store.settings()["focus_dnd"] and f["phase"] == "focus" and f["state"] == "running"
                and not outputs.gate())
        if want and not self.dnd.on:
            mins = math.ceil(max(60.0, f["ends_at"] - self.eng.now()) / 60.0)
            how = self.dnd.hold(mins)
            self.log.append({"dnd": "on", "how": how, "minutes": mins})
        elif not want and self.dnd.on:
            how = self.dnd.release()
            self.log.append({"dnd": "off", "how": how})

    # ---- staying or going -------------------------------------------------------------------
    def needed(self):
        return (self.window_open() or self.eng.needs_holder() or self.ringing_sound()
                or bool(self.ringing_alarms()))

    def maybe_quit(self):
        if self.quit_fn and not self.needed():
            self.quit_check.start(QUIT_GRACE_MS)

    def _maybe_quit_now(self):
        if self.quit_fn and not self.needed():
            self.dnd.release()
            self.quit_fn()

    def status(self):
        st = {"visible": self.window_open(), "holder": True, "gate": outputs.gate(),
              "dnd_on": self.dnd.on, "dnd_how": self.dnd.how[0] if self.dnd.how else None, "sound_playing": self.ringing_sound(),
              "wake_at": self.wake_at, "quit_pending": self.quit_check.isActive()}
        st.update(self.eng.snapshot())
        st["ringing_alarms"] = self.ringing_alarms()
        return st

    def handle(self, line, pid):
        """Socket lines of the holder (the window adds SHOW)."""
        if line.startswith("CMD "):
            try:
                op = json.loads(line[4:])
                if not isinstance(op, dict):
                    raise ValueError
            except ValueError:
                return "ERR bad command"
            ok, res = self.try_do(op, pid)
            return ("OK " + json.dumps(res, ensure_ascii=False)) if ok else ("ERR " + res)
        if line == "TICK" and outputs.in_harness():
            self.tick()
            return "OK"
        if line == "LOG" and outputs.in_harness():
            return "OK " + json.dumps(self.log)
        return None


__all__ = ["Holder", "DISPLAY_NAME"]
