"""The logic without a screen: lengths, timers, stopwatch, focus rounds, alarms, saving, the
published state and the gate. A fake clock: nothing here waits."""
import datetime as dt
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_clock import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

work = tempfile.mkdtemp(prefix="clock-engine-", dir=os.environ.get("W") or None)
os.environ["XDG_CONFIG_HOME"] = os.path.join(work, "config")
os.environ["XDG_STATE_HOME"] = os.path.join(work, "state")
os.environ["XDG_RUNTIME_DIR"] = os.path.join(work, "run")
os.makedirs(os.environ["XDG_RUNTIME_DIR"], mode=0o700)

from nfua_clock import durations, engine, outputs, store  # noqa: E402

t = Checks("engine")


def lengths():
    for text, want in (("5m", 300), ("5", 300), ("90s", 90), ("1:30", 90), ("1:02:03", 3723), ("1h20m", 4800),
                       ("2.5 min", 150), ("1h 5m 3s", 3903), ("10 minutes", 600), ("45 seconds", 45),
                       ("2,5", 150), (300, 300), ("1 hour", 3600)):
        t.eq(durations.parse(text), want, "parse %r" % (text,))
    for bad in ("", "abc", "0", "5x", "1:60", "8d", "5m5m", "-3", "9999h"):
        t.raises(ValueError, lambda b=bad: durations.parse(b), "refused length %r" % bad)
    t.eq(durations.clock_text(299.2), "5:00", "countdown rounds up")
    t.eq(durations.clock_text(0.01), "0:01", "the last part second still shows 0:01")
    t.eq(durations.clock_text(0), "0:00", "zero")
    t.eq(durations.clock_text(3723), "1:02:03", "hours")
    t.eq(durations.stopwatch_text(7.256), "0:07.25", "stopwatch hundredths (rounded down)")
    t.eq(durations.stopwatch_text(3723.4), "1:02:03.40", "stopwatch hours")
    t.eq(durations.human(90), "1 min 30 s", "human 90 s")
    t.eq(durations.human(5400), "1 h 30 min", "human 1.5 h")
    t.eq(durations.short(4830), "1h20m30s", "short form")


def timers():
    c = engine.FakeClock()
    e = engine.Engine(clock=c)
    a = e.add_timer("5m", "Tea")
    b = e.add_timer(90)
    t.eq(b["label"], "1 min 30 s timer", "default label from the length")
    t.eq(e.add_timer(90)["label"], "1 min 30 s timer (2)", "second default label is numbered")
    e.remove("1 min 30 s timer (2)")
    t.eq(e.next_deadline(), c.t + 90, "next deadline = soonest end")
    c.advance(30)
    e.pause("Tea")
    t.eq(e.left(a), 270.0, "paused keeps 4:30")
    c.advance(500)
    t.eq(e.left(a), 270.0, "paused time does not run")
    ev = e.due()
    t.eq([x["label"] for x in ev], ["1 min 30 s timer"], "only the running one ended")
    t.eq(b["state"], "done", "ended timer is done")
    t.ok(e.ringing() and e.ringing()[0] is b, "ended timer rings")
    e.dismiss(b["id"])
    t.eq(e.ringing(), [], "dismissed timer is quiet")
    t.eq(e.due(), [], "an ended timer ends once")
    e.resume("tea")
    t.eq(e.left(a), 270.0, "resumed by name (any case)")
    e.plus("Tea", 60)
    t.eq((e.left(a), a["total"]), (330.0, 360.0), "+1 min adds to time left and length")
    e.reset("Tea")
    t.eq((a["state"], a["left"]), ("idle", 360.0), "reset = ready with the full length")
    e.restart(b["id"])
    t.eq((b["state"], e.left(b)), ("running", 90.0), "restart a done timer")
    e.snooze(b["id"], 300)
    t.eq(e.left(b), 300.0, "snooze = run again for the snooze length")
    t.raises(engine.Refused, lambda: e.pause("nope"), "unknown timer refused")
    t.raises(engine.Refused, lambda: e.pause("Tea"), "pausing a ready timer refused")
    # cancel: none = soonest running; 'all'; by name
    e.resume("Tea")
    r = e.cancel()
    t.eq(r["cancelled"], [b["label"]], "cancel without a name = the one that ends first")
    r = e.cancel("all")
    t.eq(r["cancelled"], ["Tea"], "cancel all")
    t.raises(engine.Refused, lambda: e.cancel(), "cancel with nothing running refused")
    t.eq(e.next_deadline(), None, "nothing armed")
    t.ok(not e.needs_holder(), "no holder needed")
    # a done timer older than the ring time no longer rings
    x = e.add_timer(10, "Egg")
    c.advance(10)
    e.due()
    t.ok(e.needs_holder(), "a ringing timer keeps the holder")
    t.eq(e.next_wake(), x["done_at"] + engine.RING_KEEP, "the holder wakes when the ringing time ends")
    c.advance(engine.RING_KEEP + 1)
    t.ok(not e.needs_holder(), "after the ring time the holder may go")
    t.eq(e.next_wake(), None, "then nothing to wake for")
    e.plus(x["id"], 60)
    t.eq((x["state"], e.left(x)), ("running", 60.0), "+1 min on a done timer starts it for a minute")


def stopwatch():
    c = engine.FakeClock()
    e = engine.Engine(clock=c)
    t.raises(engine.Refused, lambda: e.sw("lap"), "lap while stopped refused")
    e.sw("start")
    c.advance(10.5)
    e.sw("lap")
    c.advance(8.25)
    e.sw("lap")
    c.advance(12)
    e.sw("lap")
    c.advance(9)
    e.sw("stop")
    t.eq(e.sw_elapsed(), 39.75, "elapsed after stop")
    c.advance(100)
    t.eq(e.sw_elapsed(), 39.75, "stopped stopwatch does not run")
    rows, best, worst = e.laps()
    t.eq([round(r[1], 2) for r in rows], [10.5, 8.25, 12.0], "lap times")
    t.eq((best, worst), (2, 3), "best and worst lap")
    txt = e.laps_text()
    t.ok("2\t0:08.25\t0:18.75 (best)" in txt and "3\t0:12.00\t0:30.75 (worst)" in txt, "copy text", txt)
    e.sw("toggle")
    c.advance(0.25)
    t.eq(e.sw_elapsed(), 40.0, "toggle resumes")
    e.sw("reset")
    t.eq((e.sw_elapsed(), e.stopwatch["laps"], e.stopwatch["running"]), (0.0, [], False), "reset")
    e.sw("start")
    c.advance(5)
    e.sw("lap")
    t.eq(e.laps()[1:], (None, None), "no best / worst with one lap")
    t.raises(engine.Refused, lambda: e.sw("jump"), "unknown stopwatch word")


def focus():
    c = engine.FakeClock()
    opts = {"focus_minutes": 25, "short_break_minutes": 5, "long_break_minutes": 15,
            "rounds_before_long": 2, "focus_auto_start": False}
    e = engine.Engine(clock=c, options=lambda: opts)
    e.focus_start()
    t.eq((e.focus["phase"], e.focus["state"]), ("focus", "running"), "focus started")
    t.raises(engine.Refused, e.focus_start, "second start refused")
    c.advance(10 * 60)
    e.focus_pause()
    c.advance(3600)
    e.focus_resume()
    t.eq(e.focus_status()["left"], 15 * 60.0, "pause keeps the time left")
    c.advance(15 * 60)
    ev = e.due()
    t.eq([(x["phase"], x["next"], x["waiting"]) for x in ev], [("focus", "short", True)], "focus ends, break waits")
    t.eq(e.today_count(), 1, "one round counted today")
    t.eq(e.next_deadline(), None, "a waiting break is not armed")
    e.focus_start()
    t.eq((e.focus["phase"], e.focus["state"]), ("short", "running"), "break started by hand")
    c.advance(5 * 60)
    ev = e.due()
    t.eq((ev[0]["next"], e.focus["round"]), ("focus", 2), "after the break: round 2")
    opts["focus_auto_start"] = True
    e.focus_start()
    c.advance(25 * 60)
    ev = e.due()
    t.eq((ev[0]["next"], e.focus["state"]), ("long", "running"), "round 2 of 2 -> long break, started on its own")
    t.eq(e.focus_status()["left"], 15 * 60.0, "long break length")
    e.focus_skip()
    t.eq((e.focus["phase"], e.focus["round"]), ("focus", 3), "skip the break")
    e.focus_skip()
    t.eq(e.today_count(), 2, "a skipped focus round is not counted")
    e.focus_stop()
    t.eq((e.focus["phase"], e.focus["state"], e.today_count()), ("idle", "idle", 2), "stop keeps today's count")
    # a new day starts at zero
    tomorrow = dt.datetime.fromtimestamp(c.t).replace(hour=0, minute=0, second=5) + dt.timedelta(days=1)
    c.t = tomorrow.timestamp()
    t.eq(e.today_count(), 0, "count is per day")
    # missed: the next phase is not started on its own
    e.focus_start()
    c.advance(26 * 60)
    ev = e.due(missed_before=c.t)
    t.eq((ev[0]["missed"], e.focus["state"]), (True, "waiting"), "missed focus end waits")


def alarms():
    base = dt.datetime(2026, 11, 19, 6, 0, 0)        # a Thursday
    c = engine.FakeClock(base.timestamp())
    e = engine.Engine(clock=c)
    a = e.add_alarm("07:30", "Wake", "once")
    t.eq(a["next"], dt.datetime(2026, 11, 19, 7, 30).timestamp(), "once: today 07:30")
    w = e.add_alarm("05:00", "Gym", "weekends")
    t.eq(dt.datetime.fromtimestamp(w["next"]).strftime("%a %H:%M"), "Sat 05:00", "weekends: Saturday")
    c.t = dt.datetime(2026, 11, 19, 7, 31).timestamp()
    ev = e.due()
    t.eq([x["label"] for x in ev], ["Wake"], "alarm rings")
    t.eq((a["on"], a["next"]), (False, None), "a once alarm turns itself off")
    d = e.add_alarm("07:00", "Daily", "daily")
    t.eq(dt.datetime.fromtimestamp(d["next"]).strftime("%d %H:%M"), "20 07:00", "daily: tomorrow (today's has passed)")
    e.alarm_switch("Gym", False)
    t.eq(w["next"], None, "switched off")
    e.alarm_remove("Daily")
    t.eq([x["label"] for x in e.alarms], ["Wake", "Gym"], "removed")
    for bad in ("25:00", "7", "ab:cd"):
        t.raises(ValueError, lambda b=bad: engine.parse_hhmm(b), "bad time %r" % bad)
    t.eq(engine.parse_days("mon,wed"), [0, 2], "day names")
    t.raises(ValueError, lambda: engine.parse_days("someday"), "bad days")


def saving():
    c = engine.FakeClock()
    e = store.make_engine(c)
    e.add_timer("10m", "Bread")
    e.add_timer("1m", "Short").update()
    e.pause(e.add_timer("2m", "Held")["id"])
    e.sw("start")
    e.add_alarm("08:00", "Up", "daily")
    store.save_state(e)
    t.ok(os.path.isfile(os.path.join(os.environ["XDG_STATE_HOME"], "nfua", "clock", "clock.json")),
         "state saved under ~/.local/state/nfua/clock")
    t.ok(os.path.isfile(store.state_path() + ".lastgood"), "AUD-49: non-empty save keeps clock.json.lastgood")
    c.advance(120)
    e2 = store.make_engine(c)
    t.eq([x["label"] for x in e2.timers], ["Bread", "Short", "Held"], "timers come back")
    ev = e2.due(missed_before=c.now())
    t.eq([(x["label"], x["missed"]) for x in ev], [("Short", True)], "ended while away = missed")
    t.eq(e2.left(e2.timer("Bread")), 480.0, "a running timer keeps its end time")
    t.eq(e2.left(e2.timer("Held")), 120.0, "a paused one its time left")
    t.ok(e2.stopwatch["running"] and e2.sw_elapsed() == 120.0, "the stopwatch kept running")
    # saving an empty engine does not clobber existing .lastgood
    lg_before = open(store.state_path() + ".lastgood").read()
    store.save_state(engine.Engine(clock=c))
    t.eq(open(store.state_path() + ".lastgood").read(), lg_before, "AUD-49: empty save keeps existing .lastgood")
    # a broken state file preserves .broken (without clobbering) and recovers from .lastgood
    with open(store.state_path(), "w") as f:
        f.write("{not json")
    rec = store.make_engine(c)
    t.eq([x["label"] for x in rec.timers], ["Bread", "Short", "Held"],
         "AUD-49: broken clock.json recovers from .lastgood")
    t.ok(os.path.isfile(store.state_path() + ".broken") and open(store.state_path() + ".broken").read() == "{not json",
         "AUD-49: damaged clock.json preserved as clock.json.broken")
    with open(store.state_path(), "w") as f:
        f.write("{second broken")
    store.make_engine(c)
    t.eq(open(store.state_path() + ".broken").read(), "{not json",
         "AUD-49: second corruption does not clobber existing clock.json.broken")
    # without .lastgood, a broken state file falls back to empty state and still preserves .broken
    os.unlink(store.state_path() + ".lastgood")
    os.unlink(store.state_path() + ".broken")
    with open(store.state_path(), "w") as f:
        f.write("{not json either")
    t.eq(store.make_engine(c).timers, [], "broken file without .lastgood = empty state")
    t.ok(os.path.isfile(store.state_path() + ".broken"), "broken file without .lastgood still saved as .broken")
    bad = {"timers": [{"id": "t1"}, {"id": "t2", "label": "ok", "total": 5, "state": "running", "ends_at": 9},
                      {"id": "t3", "label": "x", "total": 5, "state": "weird"}], "focus": {"phase": "nap"},
           "alarms": [{"id": "a1", "time": "99:00"}], "stopwatch": {"base": "x"}}
    e3 = engine.Engine(clock=c, data=bad)
    t.eq([x["id"] for x in e3.timers], ["t2"], "broken timer entries are dropped")
    t.eq((e3.focus["phase"], e3.alarms), ("idle", []), "broken focus / alarm entries are dropped")


def published():
    c = engine.FakeClock()
    e = engine.Engine(clock=c)
    d = store.publish_dict(e)
    t.eq((d["version"], d["active"], d["items"]), (1, None, []), "nothing active")
    e.add_timer("10m", "Long")
    e.add_timer("3m", "Soon")
    p = e.add_timer("1m", "Paused")
    e.pause(p["id"])
    e.focus_start()
    d = store.publish_dict(e)
    t.eq(d["active"]["label"], "Soon", "active = the running item that ends first")
    t.eq([i["label"] for i in d["items"]], ["Soon", "Long", "Focus", "Paused"], "running first, then paused")
    a = d["active"]
    t.eq((a["kind"], a["ends_at"], a["total"], a["paused"], a["left"]), ("timer", c.t + 180, 180.0, False, None),
         "active fields (running: end time, no time left)")
    t.eq(d["items"][-1]["left"], 60.0, "paused: time left")
    path = store.publish(e)
    t.eq(path, os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua", "clock", "state.json"), "published path")
    with open(path) as f:
        t.eq(json.load(f)["active"]["label"], "Soon", "file written")
    m1 = os.stat(path).st_mtime_ns
    c.advance(5)
    store.publish(e)
    t.eq(os.stat(path).st_mtime_ns, m1, "time passing alone does not rewrite the file")
    e.plus("Soon", 60)
    store.publish(e)
    with open(path) as f:
        t.eq(json.load(f)["active"]["total"], 240.0, "a change rewrites it")
    t.eq(oct(os.stat(os.path.dirname(path)).st_mode & 0o777), "0o700", "runtime folder private")


def settings():
    from nfua_common import cli
    t.eq(store.settings()["presets"], [60, 180, 300, 600, 1500], "default presets")
    t.eq(store.KEYS["presets"].parse("25m, 1m,1m"), [60, 1500], "presets parsed, sorted, once each")
    t.raises(cli.Bad if hasattr(cli, "Bad") else ValueError, lambda: store.KEYS["presets"].parse("x"),
             "bad preset refused")
    t.eq(store.KEYS["sound"].parse("OFF"), "off", "sound off")


def gate():
    t.eq(outputs.gate({"PATH": "/bin"}), None, "no gate without CLAUDE*")
    t.ok(outputs.gate({"CLAUDECODE": "1"}), "gate with CLAUDECODE")
    t.ok(outputs.gate({"CLAUDE_X": ""}), "gate with any CLAUDE* name, even empty")
    t.ok(outputs.gate({"ANTIGRAVITY_AGENT": "1"}), "gate with ANTIGRAVITY_AGENT")
    t.ok(outputs.gate({"AGY_SESSION": "1"}), "gate with AGY_SESSION")
    t.eq(outputs.peer_gate(os.getpid()), None, "own pid is not a peer")
    for bad in (None, "abc", True, 0, -1, 99999999):
        t.eq(outputs.peer_gate(bad), outputs.GATE_TEXT, "peer_gate(%r) fails closed" % (bad,))
    t.ok(not outputs.in_harness({}) and outputs.in_harness({"NFUA_CLOCK_TEST": "1"}), "harness detection")
    t.eq(outputs.player_argv("/x.oga", {"NFUA_CLOCK_PLAYER": "evil", "PATH": "/nonexistent"}), None,
         "own player only inside a harness")
    t.eq(outputs.player_argv("/x.oga", {"NFUA_CLOCK_PLAYER": "rec --x", "NFUA_CLOCK_TEST": "1"}),
         ["rec", "--x", "/x.oga"], "own player inside a harness")
    t.ok(outputs.find_sound("alarm-clock-elapsed") or not os.path.isdir("/usr/share/sounds/freedesktop"),
         "theme sound found by name")
    t.eq(outputs.find_sound("off"), None, "off = no sound")
    argv = outputs.notify_argv('Tea "is" done', "Body", [("snooze", "Snooze")], urgency=2)
    t.ok('"Tea \\"is\\" done"' in argv and '["snooze", "Snooze"]' in argv and "uint32 0" in argv,
         "notification command quoted", argv)


for fn in (lengths, timers, stopwatch, focus, alarms, saving, published, settings, gate):
    t.section(fn)
sys.exit(t.finish())
