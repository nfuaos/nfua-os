"""The model on the stand-in machine (known values), the unit file writer (checked with the
read-only `systemd-analyze verify` / `calendar`), the changes against the stand-in tools, the
guards. No screen, no bus, never the real systemd managers (the read-only scan of the real
machine is tests/real_scan.py, run by hand only). Everything written goes to a scratch folder
with its own HOME; the real schedule is never changed."""

import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
import wire      # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

t = Checks("model")
REAL_ENV = dict(os.environ)
work = tempfile.mkdtemp(prefix="tasksched-model-", dir=os.environ.get("W") or None)
os.environ["HOME"] = os.path.join(work, "home")
os.environ["XDG_CONFIG_HOME"] = os.path.join(work, "home", ".config")
os.environ["XDG_DATA_HOME"] = os.path.join(work, "home", ".local", "share")
os.environ.pop("XDG_SESSION_ID", None)

import fixture   # noqa: E402
env = fixture.build(os.path.join(work, "fake"))
os.environ.update(env)

import model     # noqa: E402
import sched     # noqa: E402
import units     # noqa: E402
from nfua_common import fmt   # noqa: E402

# ------------------------------------------------------------------ wording
def wording():
    t.eq(sched.calendar_text("*-*-* 03:00:00"), "At 3:00 AM every day", "daily calendar")
    t.eq(sched.calendar_text("Mon,Wed *-*-* 08:00"), "At 8:00 AM every Monday, Wednesday of every week", "weekly")
    t.eq(sched.calendar_text("*-*-01 10:00"), "At 10:00 AM on day 1 of every month", "monthly")
    t.eq(sched.calendar_text("*-*~01 23:00"), "At 11:00 PM on the last day of every month", "last day")
    t.eq(sched.calendar_text("*-01,03-15 10:00"), "At 10:00 AM on day 15 of January, March", "months")
    t.eq(sched.calendar_text("2026-12-01 10:00:00"), "At 10:00 AM on 12/01/2026", "one time (date by region)")
    t.eq(sched.calendar_text("hourly"), "Every hour", "hourly")
    t.eq(sched.calendar_text("*:0/15"), "Every 15 minutes", "every 15 minutes")
    t.eq(sched.calendar_text("*-*-* 6,18:00"), "At 6:00 AM, 6:00 PM every day", "two times a day")
    t.eq(sched.calendar_text("*-*-* 07..23:30"),
         "At 7:30 AM every day - After triggered, repeat every 1 hour for a duration of 16 hours.", "hour range")
    t.ok(sched.calendar_text("Sat *-*-1..7 18:00").startswith("On a schedule: "), "complex shown raw")
    t.eq(sched.timer_triggers({"OnBootSec": ["4min"], "OnUnitActiveSec": ["5min"]}),
         [("At system startup (delay 4 minutes) - After triggered, repeat every 5 minutes indefinitely.",
           "OnBootSec=4min; OnUnitActiveSec=5min")], "boot + repeat in plain words")
    t.eq(sched.timer_triggers({"OnStartupSec": ["0"]}), [("At log on", "OnStartupSec=0")], "log on")
    t.eq(sched.timer_triggers({"OnStartupSec": ["0"]}, user=False)[0][0], "At system startup", "system startup")
    t.eq(sched.cron_text("*/5 * * * *"), "Every 5 minutes", "cron every 5 minutes")
    t.eq(sched.cron_text("30 2 * * 1-5"),
         "At 2:30 AM every Monday, Tuesday, Wednesday, Thursday, Friday of every week", "cron weekdays")
    t.eq(sched.cron_text("@reboot"), "At system startup", "cron @reboot")
    t.eq(sched.cron_text("17 * * * *"), "Every hour at 17 minutes past", "cron hourly")
    base = time.mktime((2026, 11, 15, 22, 50, 0, 0, 0, -1))
    t.eq(time.localtime(sched.cron_next("0 3 * * *", base))[:5], (2026, 11, 16, 3, 0), "cron next: daily")
    t.eq(time.localtime(sched.cron_next("0 0 1 * *", base))[:5], (2026, 12, 1, 0, 0), "cron next: monthly")
    t.eq(time.localtime(sched.cron_next("0 9 * * 1", base))[:5], (2026, 11, 16, 9, 0), "cron next: Monday")
    t.eq(time.localtime(sched.cron_next("0 9 13 * 5", base))[:3], (2026, 11, 20), "cron next: dom OR dow")
    t.eq(sched.parse_span("1h 30min"), 5400, "time span")
    t.eq(sched.span_words(5400), "1 hour 30 minutes", "span words")
    t.eq(sched.span_text(5400), "1h 30min", "span text")


t.section(wording, "wording")


# ------------------------------------------------------------------ units
def unit_files():
    spec = {"name": "Nightly 50% check", "description": "d", "author": "tester", "created": 1,
            "triggers": [{"kind": "weekly", "time": "08:30", "days": [0, 2], "repeat": 900},
                         {"kind": "logon", "delay": 60}, {"kind": "boot"},
                         {"kind": "monthly", "time": "10:00", "monthdays": [1], "last_day": True, "months": [1, 3]},
                         {"kind": "once", "time": "09:05", "date": "2027-01-02"},
                         {"kind": "daily", "time": "03:00"}],
            "actions": [{"program": "/bin/echo", "arguments": "\"50% off\" $HOME 'two words'", "start_in": "/tmp"}],
            "settings": {"persistent": True, "random_delay": 600, "timeout": 3600, "ac_power": True},
            "enabled": True}
    tn, tt, sn, st = units.render(spec, units.slug(spec["name"]))
    t.eq((tn, sn), ("nfua-task-nightly-50-check.timer", "nfua-task-nightly-50-check.service"), "unit names from the name")
    t.ok(tt.splitlines()[0] == units.MARKER and st.splitlines()[0] == units.MARKER, "marker on line 1 of both")
    t.eq(units.read_spec(tt)["triggers"], spec["triggers"], "the task reads back from the timer")
    sec = units.parse(tt)["Timer"]
    t.eq(sec["OnCalendar"], ["Mon,Wed *-*-* 08:30:00", "*-01,03-01 10:00:00", "*-01,03~01 10:00:00",
                             "2027-01-02 09:05:00", "*-*-* 03:00:00"], "calendar lines")
    t.eq((sec["OnStartupSec"], sec["OnBootSec"], sec["OnUnitActiveSec"]), (["1min"], ["0"], ["15min"]), "monotonic lines")
    t.eq((sec["Persistent"], sec["RandomizedDelaySec"], sec["Unit"]), (["true"], ["10min"], [sn]), "settings in [Timer]")
    s = units.parse(st)
    t.eq(s["Service"]["ExecStart"], ['/bin/echo "50%% off" "$$HOME" "two words"'], "ExecStart quoted, % and $ escaped")
    t.eq((s["Service"]["Type"], s["Service"]["WorkingDirectory"], s["Service"]["TimeoutStartSec"],
          s["Unit"]["ConditionACPower"]), (["oneshot"], ["/tmp"], ["1h"], ["true"]), "service settings")
    t.eq(units.parse(st)["Unit"]["Description"], ["Nightly 50%% check"], "% escaped in Description")
    acts = model._exec_actions(s)
    t.eq(acts, [{"program": "/bin/echo", "arguments": "'50% off' '$HOME' 'two words'", "start_in": "/tmp"}],
         "ExecStart reads back to the action")
    # the real systemd checks the files (read-only tools, private runtime folder)
    d = tempfile.mkdtemp(prefix="v", dir="/tmp")
    try:
        for n, text in ((tn, tt), (sn, st)):
            with open(os.path.join(d, n), "w") as f:
                f.write(text)
        rt = os.path.join(d, "r")
        os.mkdir(rt, 0o700)
        e = {k: v for k, v in REAL_ENV.items() if k != "DBUS_SESSION_BUS_ADDRESS"}
        e["XDG_RUNTIME_DIR"] = rt
        p = subprocess.run(["systemd-analyze", "--user", "verify", "--man=no", os.path.join(d, tn), os.path.join(d, sn)],
                           capture_output=True, text=True, env=e, timeout=60)
        ours = [l for l in (p.stderr + p.stdout).splitlines() if "nfua-task-" in l]
        t.ok(p.returncode == 0 and not ours, "systemd-analyze verify accepts the pair", "\n".join(ours) or p.returncode)
        for c in sec["OnCalendar"]:
            r = subprocess.run(["systemd-analyze", "calendar", c], capture_output=True, text=True, timeout=20)
            t.ok(r.returncode == 0, "systemd-analyze calendar accepts %r" % c, r.stderr.strip())
    finally:
        import shutil
        shutil.rmtree(d, ignore_errors=True)
    t.raises(ValueError, lambda: units.check(dict(spec, name=" ")), "a task needs a name")
    t.raises(ValueError, lambda: units.check(dict(spec, actions=[])), "a task needs an action")
    t.raises(ValueError, lambda: units.check(dict(spec, triggers=[{"kind": "weekly", "time": "08:00", "days": []}])),
             "weekly needs a day")
    t.raises(ValueError, lambda: units.check(dict(spec, triggers=[{"kind": "daily", "time": "25:00"}])), "bad time")
    for bad in ("/tmp\nExecStart=/bin/sh", "/tmp\rfoo", "/tmp\0bar", "/tmp/trail\\"):
        bad_spec = dict(spec, actions=[{"program": "/bin/echo", "arguments": "hi", "start_in": bad}])
        t.raises(ValueError, lambda s=bad_spec: units.check(s), "check() rejects bad start_in %r" % bad)
        t.raises(ValueError, lambda s=bad_spec: units.render(s, "bad"), "render() rejects bad start_in %r" % bad)
    sp = units.spec_from_args({"name": "Health", "trigger": "weekly", "days": "mon,fri", "time": "02:00",
                               "program": "/bin/true"})
    t.eq(sp["triggers"][0]["days"], [0, 4], "--create days")


t.section(unit_files, "unit files")


# ------------------------------------------------------------------ stand-in machine
snap = model.scan()


def standin():
    t.eq(snap.errors, [], "no read errors")
    c = snap.counts()
    t.eq(c, fixture.COUNTS, "tasks per folder")
    names = {x.name: x for x in snap.tasks}
    t.ok("per-thing@" not in " ".join(names), "templates are not listed")
    own = names["Water the plants"]
    t.eq((own.folder, own.owned, own.status, own.author), ("", True, "Ready", "tester"), "own task: root, owned")
    t.eq(own.trigger_text, "At 7:15 AM every day", "own task trigger")
    t.eq(own.ops, {"run", "end", "enable", "disable", "edit", "delete", "export"}, "own task: every action")
    bp = names["backup-photos"]
    t.eq((bp.folder, bp.status, bp.last_result, bp.owned), ("User timers", "Ready", model.HRESULT_OK, False), "user timer")
    t.eq(bp.ops, {"run", "end", "enable", "disable", "delete", "change"}, "other user timer: full control (drop-ins)")
    t.eq((bp.settings["persistent"], bp.settings["random_delay"]), (True, 1800), "settings read from the file")
    sm = names["sync-mail"]
    t.eq(sm.last_result, "Exit code 2. (0x2)", "last result from the journal (no run this boot)")
    t.eq(sm.last_code, 2, "last code 2")
    t.ok("repeat every 15 minutes" in sm.trigger_text, "boot + repeat trigger", sm.trigger_text)
    oc = names["old-cleanup"]
    t.eq((oc.status, oc.next_run), ("Disabled", None), "disabled timer")
    lj = names["long-job"]
    t.eq((lj.status, lj.last_result), ("Running", model.HRESULT_RUNNING), "running")
    sd = names["shell-doctor"]
    t.eq(sd.folder, "NFUA shell", "shell job in its folder")
    lr = names["logrotate"]
    t.eq((lr.folder, lr.ops, lr.last_result, lr.scope, lr.admin),
         ("System timers", {"run", "end", "enable", "disable", "delete", "change"}, "Exit code 1. (0x1)", "system", True),
         "system timer: every change, as an admin change; failed")
    t.eq(lr.trigger_text, "At 12:00 AM every day", "daily shorthand")
    t.eq(lr.author, "System", "system author")
    cron = sorted(x.name for x in snap.tasks if x.kind == "cron")
    t.eq(cron, ["cron.hourly (crontab, line 3)", "echo (crontab, line 4)", "test (e2scrub_all, line 2)",
                "true (crontab, line 3)"], "cron jobs")
    e2 = names["test (e2scrub_all, line 2)"]
    t.eq((e2.ops, e2.admin, e2.cron["etc"]), ({"enable", "disable", "delete", "change"}, True, "/etc/cron.d/e2scrub_all"),
         "/etc/cron.d line: editable as an admin change, real path known")
    t.eq((names["true (crontab, line 3)"].ops, names["true (crontab, line 3)"].admin),
         ({"enable", "disable", "delete", "change"}, False), "user cron line: editable, no polkit")
    ch = names["cron.hourly (crontab, line 3)"]
    t.ok(ch.last_run and abs(ch.last_run - (time.time() - 1800)) < 120, "cron last run from the journal")
    t.eq(names["true (crontab, line 3)"].trigger_text, "Every 5 minutes", "user cron line")
    t.eq(names["echo (crontab, line 4)"].trigger_text, "At system startup", "@reboot")
    logon = {x.name: x for x in snap.tasks if x.kind == "logon"}
    t.eq(sorted(logon), ["Clipboard history", "Notes", "Old helper", "Policy agent"], "log-on entries (user copy wins)")
    t.eq((logon["Clipboard history"].status, logon["Old helper"].status, logon["Notes"].status),
         ("Ready", "Disabled", "Disabled"), "log-on status from Hidden / OnlyShowIn")
    t.eq(logon["Clipboard history"].actions[0]["arguments"], "--clip", "field codes removed from Exec")
    t.eq(logon["Notes"].ops, {"autoruns"}, "log-on: only the link to NFUA Startup")
    j = own.as_json()
    t.ok(j["location"] == "\\" and j["allowed"] and j["next_run"], "as_json")
    t.eq(model.quick_counts()["System timers"], 3, "quick counts")
    runs, summ = model.overview(model.Tools(), snap)
    t.eq((summ["failed"] >= 2, summ["running"]), (True, 1), "overview: failed runs and the running one", summ)
    t.ok(any(r["name"] == "sync-mail" and r["code"] == 2 for r in runs), "overview: the failed sync-mail run")
    h = model.history(model.Tools(), sm)
    t.ok(h and h[0]["category"] in ("Action start failed", "Task failed"), "history newest first", h[:1])
    t.ok(any(r["event_id"] == 100 for r in h) and any(r["event_id"] == 201 for r in h), "history: started + action completed")
    a = model.Task(name="b", next_run=100.0)
    b = model.Task(name="A", next_run=100.0)
    c = model.Task(name="c", next_run=None)
    d = model.Task(name="d", next_run=50.0)
    t.eq([x.name for x in model.active_order([c, a, b, d])], ["d", "A", "b", "c"],
         "active order: next run, ties by name, no next run last")
    t.eq(fixture.changing_calls(env), [], "reading changed nothing")


t.section(standin, "stand-in machine")


# ------------------------------------------------------------------ changes against the stand-ins
def changes():
    ch = model.Changes()
    names = {x.name: x for x in model.scan().tasks}
    bp = names["backup-photos"]
    ch.run(bp)
    t.eq(fixture.calls(env)[-1], ["systemctl", "--user", "start", "--no-block", "backup-photos.service"], "Run")
    s2 = {x.name: x for x in model.scan().tasks}
    t.eq(s2["backup-photos"].status, "Running", "running after Run")
    ch.end(s2["backup-photos"])
    t.eq(fixture.calls(env)[-1], ["systemctl", "--user", "stop", "backup-photos.service"], "End")
    ch.disable(bp)
    t.eq({x.name: x for x in model.scan().tasks}["backup-photos"].status, "Disabled", "Disable")
    ch.enable(bp)
    t.eq({x.name: x for x in model.scan().tasks}["backup-photos"].status, "Ready", "Enable")
    t.raises(model.ChangeRefused, lambda: ch.update(bp, fixture.OWN_SPEC),
             "a full rewrite stays for tasks created here (others get drop-ins)")
    t.raises(model.ChangeRefused, lambda: ch.run(names["logrotate"]), "system timer: refused without the warning's yes")
    t.ok(not any(c[0] == "systemctl" and "--user" not in c and len(c) > 1 and c[1] in
                 ("start", "stop", "enable", "disable", "daemon-reload") for c in fixture.calls(env)),
         "... nothing sent to the system manager")
    # create
    spec = units.spec_from_args({"name": "Nightly health", "trigger": "daily", "time": "03:30",
                                 "program": "/bin/true", "arguments": "--doctor"})
    plan = model.dry_run(spec)
    t.eq([os.path.basename(p) for p, _ in plan], ["nfua-task-nightly-health.timer", "nfua-task-nightly-health.service"], "dry run names")
    t.ok(not os.path.exists(plan[0][0]), "dry run writes nothing")
    tn = ch.create(spec)
    t.eq(tn, "nfua-task-nightly-health.timer", "created")
    t.ok(os.path.exists(plan[0][0]) and units.is_own_file(plan[0][0]), "file written with the marker")
    t.eq(fixture.calls(env)[-2:], [["systemctl", "--user", "daemon-reload"],
                                   ["systemctl", "--user", "enable", "--now", tn]], "reload + enable --now")
    s3 = {x.name: x for x in model.scan().tasks}
    nh = s3["Nightly health"]
    t.eq((nh.folder, nh.owned, nh.status, nh.trigger_text), ("", True, "Ready", "At 3:30 AM every day"), "new task listed")
    t.eq(ch.create(dict(spec)), "nfua-task-nightly-health-2.timer", "second task with the same name gets -2")
    # update
    spec2 = dict(spec, triggers=[{"kind": "weekly", "time": "04:00", "days": [6]}], description="weekly now")
    ch.update(nh, spec2)
    s4 = {x.name: x for x in model.scan().tasks}
    t.eq(s4["Nightly health"].trigger_text, "At 4:00 AM every Sunday of every week", "edited trigger")
    t.eq(s4["Nightly health"].description, "weekly now", "edited description")
    t.eq(s4["Nightly health"].created, nh.created, "created time kept")
    t.ok(os.listdir(os.path.join(model.app_data(), "backups")), "old files kept in backups/")
    # permissions on app_data, backups, deleted, per-run dirs, backup files, and changes.log
    ad = model.app_data()
    t.eq(oct(os.stat(ad).st_mode & 0o777), "0o700", "app_data is 0700")
    broot = os.path.join(ad, "backups")
    t.eq(oct(os.stat(broot).st_mode & 0o777), "0o700", "backups/ is 0700")
    for bd in os.listdir(broot):
        bdp = os.path.join(broot, bd)
        t.eq(oct(os.stat(bdp).st_mode & 0o777), "0o700", "backup run dir is 0700")
        for bf in os.listdir(bdp):
            t.eq(oct(os.stat(os.path.join(bdp, bf)).st_mode & 0o777), "0o600", "backup file is 0600")
    # export
    out = tempfile.mkdtemp(dir=work)
    files = ch.export(s4["Nightly health"], out)
    t.eq(sorted(os.listdir(out)), ["nfua-task-nightly-health.service", "nfua-task-nightly-health.timer"], "export")
    # delete
    d = ch.delete(s4["Nightly health"])
    t.ok(not os.path.exists(plan[0][0]) and os.path.exists(os.path.join(d, "nfua-task-nightly-health.timer")),
         "delete moves the files to deleted/")
    t.eq(oct(os.stat(os.path.join(ad, "deleted")).st_mode & 0o777), "0o700", "deleted/ is 0700")
    t.eq(oct(os.stat(d).st_mode & 0o777), "0o700", "deleted run dir is 0700")
    t.eq(oct(os.stat(os.path.join(d, "nfua-task-nightly-health.timer")).st_mode & 0o777), "0o600", "deleted file is 0600")
    t.ok("Nightly health" not in {x.name for x in model.scan().tasks if x.unit == tn}, "gone from the list")
    t.eq(oct(os.stat(model.log_path()).st_mode & 0o777), "0o600", "changes.log is 0600")
    log = open(model.log_path()).read()
    for w in ("RUN", "END", "DISABLE", "ENABLE", "CREATE", "CHANGE", "DELETE"):
        t.ok(re.search(r"\t%s\t.*\tundo: \S" % w, log), "changes.log: %s with an undo hint" % w)
    # the guards
    os.environ["NFUA_TASKSCHED_READONLY"] = "1"
    t.raises(model.ChangeRefused, lambda: ch.run(bp), "READONLY refuses")
    t.raises(model.ChangeRefused, lambda: ch.create(spec), "READONLY refuses create")
    del os.environ["NFUA_TASKSCHED_READONLY"]
    saved = os.environ.pop("NFUA_TASKSCHED_BIN")
    os.environ.setdefault("NFUA_COMMON_RESTART_TEST", "/dev/null")
    t.raises(model.ChangeRefused, lambda: model.Changes().run(bp), "harness without stand-ins refuses")
    os.environ["NFUA_TASKSCHED_BIN"] = saved
    t.eq(model.Tools().path("systemctl"), os.path.join(saved, "systemctl"), "tools come from the stand-in folder")
    os.environ["NFUA_TASKSCHED_BIN"] = os.path.join(work, "nothing")
    t.raises(FileNotFoundError, lambda: model.Tools().path("systemctl"), "no fallback to the real tool")
    os.environ["NFUA_TASKSCHED_BIN"] = saved


t.section(changes, "changes")


def by_name():
    return {x.name: x for x in model.scan().tasks}


def full_control():
    ch = model.Changes()
    n = by_name()
    bp = n["backup-photos"]
    t.eq(model.warning(bp, "delete"), None, "a user timer: no red warning (a plain confirmation)")
    t.ok(model.warning(n["shell-doctor"], "disable"), "a NFUA shell timer: a warning")
    # a user timer not created here: the schedule through a drop-in
    t.raises(model.ChangeRefused, lambda: ch.change(bp, {"schedule": ["OnSomething=1"]}), "unknown schedule key refused")
    t.raises(model.ChangeRefused, lambda: ch.change(bp, {"schedule": []}), "no trigger refused")
    ch.change(bp, {"schedule": ["OnCalendar=*-*-* 05:00:00"], "persistent": False, "random_delay": 0,
                   "command": "/usr/bin/rsync -a /home/tester/Pictures /nas"})
    dp = os.path.join(model.unit_dir(), "backup-photos.timer.d", model.DROPIN)
    sp = os.path.join(model.unit_dir(), "backup-photos.service.d", model.DROPIN)
    txt = open(dp).read()
    t.ok("OnCalendar=\n" in txt and "OnCalendar=*-*-* 05:00:00" in txt and "Persistent=false" in txt,
         "timer drop-in resets the schedule and sets the new one", txt)
    t.ok("ExecStart=\nExecStart=/usr/bin/rsync -a /home/tester/Pictures /nas" in open(sp).read(), "service drop-in: command")
    t.eq(fixture.calls(env)[-2:], [["systemctl", "--user", "daemon-reload"],
                                   ["systemctl", "--user", "restart", "backup-photos.timer"]], "reload + restart the timer")
    t.ok(open(os.path.join(model.unit_dir(), "backup-photos.timer")).read().count("03:00") == 1, "unit file untouched")
    b2 = by_name()["backup-photos"]
    t.eq((b2.trigger_text, "revert" in b2.ops, b2.actions[0]["arguments"].endswith("/nas")),
         ("At 5:00 AM every day", True, True), "the list shows the drop-in's schedule and command")
    ch.revert(b2)
    t.ok(not os.path.exists(dp) and not os.path.exists(sp), "revert: our drop-ins gone")
    t.eq(by_name()["backup-photos"].trigger_text, bp.trigger_text, "... back to the unit file's schedule")
    # delete a user timer not created here: moved away, restorable
    ch.delete(by_name()["old-cleanup"])
    t.ok(not os.path.exists(os.path.join(model.unit_dir(), "old-cleanup.timer")), "user timer deleted (moved)")
    t.ok("old-cleanup" not in by_name(), "gone from the list")
    dl = os.path.join(model.app_data(), "deleted")
    t.ok(any("old-cleanup.timer" in fs for _d, _s, fs in os.walk(dl)), "the file is in deleted/")
    t.ok(os.path.exists(os.path.join(model.unit_dir(), "old-cleanup.service")), "its service stays")
    # system timers: warning confirmed, systemctl without --user (polkit asks)
    lr = n["logrotate"]
    ch.run(lr, confirmed=True)
    t.eq(fixture.calls(env)[-1], ["systemctl", "start", "--no-block", "logrotate.service"], "system Run: system scope")
    st = fixture.state(env)
    st["polkit"] = "deny"
    _save(st)
    try:
        ch.disable(lr, confirmed=True)
        t.ok(False, "polkit refusal raises")
    except model.ChangeRefused as e:
        t.ok("Access denied" in str(e), "polkit refusal comes back in words", str(e))
    st = fixture.state(env)
    st["polkit"] = "allow"
    _save(st)
    w = model.warning(lr, "change")
    t.ok(w and "drop-in /etc/systemd/system/logrotate.timer.d/" in w["text"] and "polkit" in w["text"],
         "system change: the warning says what is written and that polkit asks", w)
    ch.change(lr, {"schedule": ["OnCalendar=*-*-* 01:30:00"], "persistent": True, "random_delay": 60}, confirmed=True)
    sr = [c for c in fixture.calls(env) if c[0] == "systemd-run"][-1]
    t.ok("--wait" in sr and "--expand-environment=no" in sr and "/etc/systemd/system/logrotate.timer.d/" + model.DROPIN in sr,
         "root helper via systemd-run --wait --expand-environment=no")
    t.ok("dirname --" in model.ROOT_SCRIPT and "trap 'rm -f -- \"$tmp\"' EXIT" in model.ROOT_SCRIPT,
         "ROOT_SCRIPT uses dirname -- and EXIT cleanup trap")
    i = sr.index("/bin/sh")
    t.ok(sr[i + 1] == "-c" and sr[i + 2] == model.ROOT_SCRIPT, "root runs only /bin/sh with the fixed inline script")
    t.ok(not any(w in " ".join(sr) for w in ("python", "/Claude/", os.environ["HOME"])),
         "nothing from the home folder runs as root")
    local = os.path.join(env["NFUA_TASKSCHED_ETC"], "systemd", "system", "logrotate.timer.d", model.DROPIN)
    t.ok(os.path.exists(local) and "OnCalendar=*-*-* 01:30:00" in open(local).read(), "system drop-in written")
    t.eq(fixture.calls(env)[-2:], [["systemctl", "daemon-reload"], ["systemctl", "restart", "logrotate.timer"]],
         "system reload + restart")
    l2 = by_name()["logrotate"]
    t.eq((l2.trigger_text, l2.ours), ("At 1:30 AM every day", ["/etc/systemd/system/logrotate.timer.d/" + model.DROPIN]),
         "the system timer shows our drop-in")
    ch.revert(l2, confirmed=True)
    t.ok(not os.path.exists(local) and not os.path.exists(os.path.dirname(local)), "system drop-in removed")
    t.raises(model.ChangeRefused, lambda: ch.root("write", "/etc/passwd", "x"), "root helper: other paths refused")
    t.raises(model.ChangeRefused, lambda: ch.root("remove", "/etc/cron.d/../passwd"), "... also with ..")
    # delete: package-shipped = mask; /etc = removed with a copy
    ch.delete(n["fstrim"], confirmed=True)
    t.eq(fixture.calls(env)[-1], ["systemctl", "mask", "--now", "fstrim.timer"], "package timer: masked")
    ns = n["nas-sync"]
    ch.delete(ns, confirmed=True)
    t.ok(not os.path.exists(os.path.join(env["NFUA_TASKSCHED_ETC"], "systemd", "system", "nas-sync.timer")),
         "/etc timer removed by the root helper")
    t.ok(any("nas-sync.timer" in fs for _d, _s, fs in os.walk(dl)), "... a copy kept in deleted/")
    t.ok("nas-sync" not in by_name(), "... gone from the list")
    # the user crontab
    tr = n["true (crontab, line 3)"]
    ch.disable(tr)
    t.ok(fixture.state(env)["crontab"].splitlines()[2].startswith(model.DISABLED_TAG), "cron Disable: line commented")
    t2 = by_name()["true (crontab, line 3)"]
    t.eq((t2.status, t2.next_run), ("Disabled", None), "disabled cron line listed as Disabled")
    t.raises(model.ChangeRefused, lambda: ch.enable(tr), "a stale task (line changed since) is refused")
    ch.enable(t2)
    t.eq(fixture.state(env)["crontab"].splitlines()[2], "*/5 * * * * /usr/bin/true check-disk", "Enable: back as it was")
    t.raises(model.ChangeRefused, lambda: ch.change(by_name()["true (crontab, line 3)"], {"schedule": "1 2 3", "command": "x"}),
             "bad cron schedule refused")
    ch.change(by_name()["true (crontab, line 3)"], {"schedule": "0 * * * *", "command": "/usr/bin/true hourly"})
    t.eq(by_name()["true (crontab, line 3)"].trigger_text, "Every hour", "cron Change")
    ch.delete(by_name()["echo (crontab, line 4)"])
    t.ok("echo hello" not in fixture.state(env)["crontab"], "cron Delete")
    bk = [os.path.join(d, f) for d, _s, fs in os.walk(os.path.join(model.app_data(), "backups"))
          for f in fs if f == "crontab.txt"]
    t.ok(len(bk) >= 4, "every crontab change backed up first", bk)
    log = open(model.log_path()).read()
    t.ok(re.search(r"\tCRON DELETE\tcrontab line 4\tundo: crontab \S+crontab.txt", log), "undo: crontab BACKUP")
    # /etc/cron.d: warning names the package, polkit, the whole file backed up
    e2 = n["test (e2scrub_all, line 2)"]
    w = model.warning(e2, "disable")
    t.ok("e2fsprogs" in w["text"] and "dpkg" in w["text"] and "polkit" in w["text"], "cron.d warning: package, dpkg, polkit", w)
    t.raises(model.ChangeRefused, lambda: ch.disable(e2), "cron.d: refused without the warning's yes")
    ch.disable(e2, confirmed=True)
    f = os.path.join(env["NFUA_TASKSCHED_ETC"], "cron.d", "e2scrub_all")
    t.ok(open(f).read().splitlines()[1].startswith(model.DISABLED_TAG) and open(f).read().startswith("# from the package"),
         "cron.d line disabled, the rest kept")
    t.eq(oct(os.stat(f).st_mode & 0o777), "0o644", "cron.d file stays 0644")
    t.ok(any(fs == ["e2scrub_all"] or "e2scrub_all" in fs for _d, _s, fs in
             os.walk(os.path.join(model.app_data(), "backups"))), "cron.d file backed up first")
    ch.enable(by_name()["test (e2scrub_all, line 2)"], confirmed=True)
    t.ok(not open(f).read().splitlines()[1].startswith("#"), "cron.d line enabled again")
    st = fixture.state(env)
    st["root_fail"] = True
    _save(st)
    t.raises(model.ChangeRefused, lambda: ch.disable(by_name()["test (e2scrub_all, line 2)"], confirmed=True),
             "a failing root helper raises")
    st = fixture.state(env)
    st["root_fail"] = False
    _save(st)


def _save(st):
    import fcntl
    import json
    with open(env["NFUA_TASKSCHED_FAKE"] + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with open(env["NFUA_TASKSCHED_FAKE"] + ".t", "w") as f:
            json.dump(st, f)
        os.replace(env["NFUA_TASKSCHED_FAKE"] + ".t", env["NFUA_TASKSCHED_FAKE"])


t.section(full_control, "full control (warnings, drop-ins, cron, polkit)")


def chain():
    import tempfile
    from nfua_common import automation
    clean = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
    for marker in ("CLAUDE_TEST_MARK", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        p = subprocess.Popen(["/bin/sh", "-c", "env -i /bin/sleep 20 & wait"], env=dict(clean, **{marker: "1"}))
        try:
            kid = None
            for _ in range(100):
                try:
                    kid = int(open("/proc/%d/task/%d/children" % (p.pid, p.pid)).read().split()[0])
                    break
                except (OSError, IndexError, ValueError):
                    time.sleep(0.02)
            hit = model.agent_in_chain(kid)
            t.ok(hit and hit.startswith("%d " % p.pid), "env -i under %s parent: found" % marker, hit)
        finally:
            os.kill(p.pid, 15)
            p.wait()
    with tempfile.TemporaryDirectory() as fake:
        for pid, ppid, envb in ((50, 40, b"A=1"), (40, 1, b"B=2")):
            os.makedirs(os.path.join(fake, str(pid)), exist_ok=True)
            open(os.path.join(fake, str(pid), "environ"), "wb").write(envb)
            open(os.path.join(fake, str(pid), "stat"), "w").write("%d (x) S %d 1\n" % (pid, ppid))
        t.eq(model.agent_in_chain(50, proc=fake), None, "clean fake proc chain passes")
        open(os.path.join(fake, "40", "stat"), "w").write("40 (x) S 0 1\n")
        t.ok(model.agent_in_chain(50, proc=fake), "ppid=0 before pid 1 fails closed")
        t.ok(model.agent_in_chain(0, proc=fake), "pid=0 fails closed")
        open(os.path.join(fake, "40", "stat"), "w").write("40 (x) S 50 1\n")
        t.ok(model.agent_in_chain(50, proc=fake), "cycle in proc chain fails closed")
        os.unlink(os.path.join(fake, "40", "stat"))
        t.ok(model.agent_in_chain(50, proc=fake), "missing stat fails closed")
    base = {k: v for k, v in os.environ.items() if not automation.is_marker(k) and k not in ("NFUA_TASKSCHED_BIN", "NFUA_COMMON_RESTART_TEST")}
    code = ("import sys; sys.path.insert(0, %r); import model\n"
            "try:\n model.Tools().guard(); print('OPEN')\n"
            "except model.ChangeRefused as e: print('REFUSED:' + str(e))" % os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    for marker in ("CLAUDE_TEST_MARK", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        out = subprocess.run([sys.executable, "-c", code], env=dict(base, **{marker: "1"}),
                             capture_output=True, text=True, timeout=20).stdout
        t.ok(out.startswith("REFUSED:") and automation.label() in out, "%s: real changes refused" % marker, out)


t.section(chain, "Agent session gate")


# ------------------------------------------------------------------ tasks written before the rename
def old_names():
    """The old timer prefix, marker lines, drop-in and disabled tag come from the shell's
    transition table: an old task stays listed, editable and deletable as the app's own."""
    old = wire.old_names()
    t.ok(bool(old), "the old app name comes from the transition table", old)
    if not old:
        return
    o = old[0]
    op = wire.old_task_prefixes()[0]
    t.ok(op != units.PREFIX and op.endswith("task-"), "an old timer prefix besides " + units.PREFIX, op)
    ud = model.unit_dir()
    spec = units.spec_from_args({"name": "Old water", "trigger": "daily", "time": "06:10", "program": "/bin/true"})
    tname, ttext, sname, stext = units.render(spec, "old-water", op)
    head = "# %s: created by the build before the rename; edit or delete it there." % o
    ttext = ttext.replace(units.MARKER, head).replace(units.SPEC_TAG, "# %s-task: " % o)
    stext = stext.replace(units.MARKER, head)
    for n, text in ((tname, ttext), (sname, stext)):
        with open(os.path.join(ud, n), "w") as fh:
            fh.write(text)
    t.ok(units.is_own_file(os.path.join(ud, tname)), "an old-marker file is the app's own")
    t.eq(units.split_unit(tname), (op, "old-water"), "split_unit knows the old prefix")
    ch = model.Changes()
    ot = {x.name: x for x in model.scan().tasks}.get("Old water")
    t.ok(ot is not None and ot.owned and "edit" in ot.ops and ot.folder == "", "old task listed as own and editable",
         ot and (ot.owned, ot.ops, ot.folder))
    if ot is None:
        return
    ch.update(ot, dict(spec, triggers=[{"kind": "daily", "time": "07:20"}], description="edited after the rename"))
    t.ok(os.path.exists(os.path.join(ud, tname)) and not os.path.exists(os.path.join(ud, units.PREFIX + "old-water.timer")),
         "edit keeps the old unit names (no second pair)")
    first = open(os.path.join(ud, tname)).readline().rstrip("\n")
    t.eq(first, units.MARKER, "edit writes the new marker line")
    o2 = {x.name: x for x in model.scan().tasks}["Old water"]
    t.eq((o2.trigger_text, o2.description), ("At 7:20 AM every day", "edited after the rename"), "edited old task read back")
    d = ch.delete(o2)
    t.ok(not os.path.exists(os.path.join(ud, tname)) and os.path.exists(os.path.join(d, tname)),
         "an old task can be deleted (moved to deleted/)")
    # a drop-in written under the old name: the app's own; Change replaces it, Revert removes it
    bp = {x.name: x for x in model.scan().tasks}["backup-photos"]
    odir = os.path.join(ud, "backup-photos.timer.d")
    os.makedirs(odir, exist_ok=True)
    oldd = os.path.join(odir, "90-%s.conf" % o)
    with open(oldd, "w") as fh:
        fh.write("[Timer]\nOnCalendar=\nOnCalendar=*-*-* 09:09:00\n")
    bp = {x.name: x for x in model.scan().tasks}["backup-photos"]
    t.ok(oldd in bp.ours, "an old-name drop-in counts as this app's", bp.ours)
    ch.change(bp, {"schedule": ["OnCalendar=*-*-* 05:05:00"], "persistent": False, "random_delay": 0})
    t.ok(not os.path.exists(oldd) and os.path.exists(os.path.join(odir, model.DROPIN)),
         "Change writes the new drop-in and removes the old one")
    ch.revert({x.name: x for x in model.scan().tasks}["backup-photos"])
    t.ok(not os.path.exists(os.path.join(odir, model.DROPIN)), "Revert removes this app's drop-ins")
    t.ok(model.ROOT_PATHS.match("/etc/systemd/system/x.timer.d/90-%s.conf" % o) and
         model.ROOT_PATHS.match("/etc/systemd/system/x.timer.d/" + model.DROPIN), "root helper allows both drop-in names")
    # a crontab line disabled before the rename
    tag = "#%sdisabled# " % op
    cr = fixture.state(env)["crontab"].rstrip("\n") + "\n" + tag + "15 4 * * * /usr/bin/true old-tag\n"
    p = os.path.join(work, "crontab.in")
    with open(p, "w") as fh:
        fh.write(cr)
    model.Tools().run(["crontab", p])
    ln = [x for x in model.scan().tasks if x.kind == "cron" and "old-tag" in (x.cron or {}).get("text", "")]
    t.ok(len(ln) == 1 and not ln[0].enabled, "an old-tag disabled cron line is listed as Disabled")
    if ln:
        ch.enable(ln[0])
        t.ok("15 4 * * * /usr/bin/true old-tag" in fixture.state(env)["crontab"].splitlines(), "Enable takes the old tag off")


t.section(old_names, "tasks from before the rename")


# ------------------------------------------------------------------ the code itself
def code():
    src = "".join(open(os.path.join(HERE, n)).read() for n in ("model.py", "app.py", "run.py"))
    t.ok("sudo" not in re.sub(r"(no sudo|#.*|\"\"\".*?\"\"\")", "", src, flags=re.S), "no sudo in the code")


t.section(code, "code")


def missing_crontab():
    saved_bin = os.environ.pop("NFUA_TASKSCHED_BIN", None)
    saved_path = os.environ.get("PATH", "")
    empty_dir = os.path.join(work, "no-crontab-bin")
    os.makedirs(empty_dir, exist_ok=True)
    os.environ["PATH"] = empty_dir
    try:
        errs = []
        jobs = model.read_cron(model.Tools(), errs)
        user_jobs = [j for j in jobs if not (j.cron or {}).get("system")]
        t.eq((user_jobs, errs), ([], []), "AUD-29: missing crontab skipped silently with zero errors")
    finally:
        os.environ["PATH"] = saved_path
        if saved_bin is not None:
            os.environ["NFUA_TASKSCHED_BIN"] = saved_bin


t.section(missing_crontab, "AUD-29 missing crontab")
# The read-only pass over the real machine is NOT part of the suite (test runs never talk to the
# user's session, even read-only): run tests/real_scan.py by hand.
sys.exit(t.finish())
