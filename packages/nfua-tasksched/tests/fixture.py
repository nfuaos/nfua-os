"""The stand-in machine: known timers, journal lines, crontab and autostart entries.

    env = fixture.build(base)      # writes everything under `base`, returns the variables
    os.environ.update(env)

Nothing here touches the real machine: the unit folder, the autostart folders, the /etc
stand-in and the stand-in tools all live under `base`; $NFUA_TASKSCHED_BIN points the app at
the stand-ins (and nothing falls back to the real tools while it is set)."""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import units  # noqa: E402

S = 1000000
MSG = {"start": "7d4958e842da4a758f6c1cdc7b36dcc5", "done": "39f53479d3a045ac8e11786248231fbf",
       "failed": "be02cf6855d2428ba40df7e9d022f03d", "exit": "98e322203f7a4ed290d09fe03c09fe15",
       "result": "d9b373ed55a64feb8242e02dbe79a49c"}

OWN_SPEC = {"name": "Water the plants", "description": "Reminds me every morning",
            "author": "tester", "created": 1790000000,
            "triggers": [{"kind": "daily", "time": "07:15"}],
            "actions": [{"program": "/usr/bin/notify-send", "arguments": "'Water the plants'",
                         "start_in": ""}],
            "settings": {"persistent": True, "random_delay": 0, "timeout": 3600, "ac_power": False},
            "enabled": True}

# folder -> number of tasks the stand-in machine shows
COUNTS = {"Task Scheduler Library": 1, "NFUA shell": 1, "User timers": 4, "System timers": 3,
          "Cron": 4, "At log on": 4}


def _w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def _today(h, m, days=0):
    t = time.localtime()
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday + days, h, m, 0, 0, 0, -1))


def _j(unit, mid, t, scope="user", **kw):
    e = {"MESSAGE_ID": MSG[mid], "__REALTIME_TIMESTAMP": str(int(t * S)), "PRIORITY": "6"}
    e["USER_UNIT" if scope == "user" else "UNIT"] = unit
    words = {"start": "Starting %s...", "done": "Finished %s.", "failed": "Failed to start %s.",
             "exit": "%s: Main process exited, code=exited, status=" + str(kw.get("EXIT_STATUS", 0)),
             "result": "%s: Failed with result 'exit-code'."}
    e["MESSAGE"] = words[mid] % unit
    if mid == "done":
        e["JOB_RESULT"] = "done"
    if mid == "failed":
        e["JOB_RESULT"] = "failed"
    e.update({k: str(v) for k, v in kw.items()})
    return e


def timer_text(desc, **keys):
    lines = ["[Unit]", "Description=" + desc, "", "[Timer]"]
    for k, v in keys.items():
        for x in (v if isinstance(v, list) else [v]):
            lines.append("%s=%s" % (k, x))
    lines += ["", "[Install]", "WantedBy=timers.target", ""]
    return "\n".join(lines)


def service_text(desc, cmd):
    return "[Unit]\nDescription=%s\n\n[Service]\nType=oneshot\nExecStart=%s\n" % (desc, cmd)


def build(base):
    import pwd
    base = os.path.abspath(base)
    home = os.environ.get("HOME") or os.path.join(base, "home")
    real = pwd.getpwuid(os.getuid()).pw_dir
    cfg_now = os.path.realpath(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"))
    if os.path.realpath(home) == os.path.realpath(real) or cfg_now == os.path.realpath(os.path.join(real, ".config")):
        raise SystemExit("fixture: refusing to build in the real home (%s)" % home)
    cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    ud = os.path.join(cfg, "systemd", "user")
    sysd = os.path.join(base, "lib", "systemd", "system")
    etc = os.path.join(base, "etc")
    xdg = os.path.join(base, "xdg")
    bindir = os.path.join(base, "bin")
    os.makedirs(bindir, exist_ok=True)
    for n in ("systemctl", "journalctl", "crontab", "systemd-run", "dpkg-query"):
        p = os.path.join(bindir, n)
        if os.path.lexists(p):
            os.remove(p)
        os.symlink(os.path.join(HERE, "fake", "fakesys.py"), p)

    now = time.time()
    # ---- user timers
    _w(os.path.join(ud, "backup-photos.timer"),
       timer_text("Back up photos", OnCalendar="*-*-* 03:00:00", Persistent="true", RandomizedDelaySec="30min"))
    _w(os.path.join(ud, "backup-photos.service"),
       service_text("Back up photos", "/usr/bin/rsync -a /home/tester/Pictures /backup"))
    _w(os.path.join(ud, "sync-mail.timer"), timer_text("Sync mail", OnBootSec="2min", OnUnitActiveSec="15min"))
    _w(os.path.join(ud, "sync-mail.service"), service_text("Sync mail", "/usr/bin/mbsync -a"))
    _w(os.path.join(ud, "old-cleanup.timer"), timer_text("Old cleanup", OnCalendar="Mon,Thu *-*-* 18:30:00"))
    _w(os.path.join(ud, "old-cleanup.service"), service_text("Old cleanup", "/usr/bin/find /tmp -mtime +7 -delete"))
    _w(os.path.join(ud, "long-job.timer"), timer_text("Long job", OnCalendar="*-*-* 12:00:00"))
    _w(os.path.join(ud, "long-job.service"), service_text("Long job", "/usr/bin/sleep 600"))
    _w(os.path.join(ud, "shell-doctor.timer"), timer_text("Shell doctor", OnCalendar="*-*-* 02:30:00"))
    _w(os.path.join(ud, "shell-doctor.service"),
       service_text("Shell doctor", "%s/.local/bin/nfua-shell --doctor" % home))
    tname, ttext, sname, stext = units.render(OWN_SPEC, units.slug(OWN_SPEC["name"]))
    _w(os.path.join(ud, tname), ttext)
    _w(os.path.join(ud, sname), stext)
    # a template is never listed
    _w(os.path.join(ud, "per-thing@.timer"), timer_text("Template", OnCalendar="daily"))

    t3 = _today(3, 0)
    if t3 > now:
        t3 -= 86400
    user_units = {
        "backup-photos.timer": {"UnitFileState": "enabled", "ActiveState": "active", "SubState": "waiting",
                                "Next": int((t3 + 86400) * S), "Last": int(t3 * S)},
        "backup-photos.service": {"ActiveState": "inactive", "SubState": "dead", "Result": "success",
                                  "ExecMainStatus": "0", "ExecMainStartTimestamp": "@%d" % t3},
        "sync-mail.timer": {"UnitFileState": "enabled", "ActiveState": "active", "SubState": "waiting",
                            "Next": int((now + 600) * S), "Last": int((now - 300) * S)},
        "sync-mail.service": {"ActiveState": "inactive", "SubState": "dead", "Result": "exit-code",
                              "ExecMainStatus": "2", "ExecMainStartTimestamp": ""},
        "old-cleanup.timer": {"UnitFileState": "disabled", "ActiveState": "inactive", "SubState": "dead"},
        "old-cleanup.service": {"ActiveState": "inactive", "SubState": "dead"},
        "long-job.timer": {"UnitFileState": "enabled", "ActiveState": "active", "SubState": "running",
                           "Next": int((_today(12, 0, 1)) * S), "Last": int((now - 120) * S)},
        "long-job.service": {"ActiveState": "activating", "SubState": "start", "Result": "success",
                             "ExecMainStatus": "0", "ExecMainStartTimestamp": "@%d" % (now - 120)},
        "shell-doctor.timer": {"UnitFileState": "enabled", "ActiveState": "active", "SubState": "waiting",
                               "Next": int(_today(2, 30, 1) * S), "Last": int(_today(2, 30) * S)},
        "shell-doctor.service": {"ActiveState": "inactive", "SubState": "dead", "Result": "success",
                                 "ExecMainStatus": "0", "ExecMainStartTimestamp": "@%d" % _today(2, 30)},
        tname: {"UnitFileState": "enabled", "ActiveState": "active", "SubState": "waiting",
                "Next": int(_today(7, 15, 1) * S), "Last": int(_today(7, 15) * S)},
        sname: {"ActiveState": "inactive", "SubState": "dead", "Result": "success", "ExecMainStatus": "0",
                "ExecMainStartTimestamp": "@%d" % _today(7, 15)},
        "per-thing@.timer": {"UnitFileState": "static"},
    }
    # ---- system timers (files in the stand-in /usr/lib)
    _w(os.path.join(sysd, "logrotate.timer"), timer_text("Daily rotation of log files", OnCalendar="daily",
                                                         Persistent="true", AccuracySec="1h"))
    _w(os.path.join(sysd, "logrotate.service"), service_text("Rotate log files", "/usr/sbin/logrotate /etc/logrotate.conf"))
    _w(os.path.join(sysd, "fstrim.timer"), timer_text("Discard unused blocks once a week", OnCalendar="weekly"))
    _w(os.path.join(sysd, "fstrim.service"), service_text("Discard unused blocks", "/sbin/fstrim --listed-in /etc/fstab"))
    # an admin's own system timer in the stand-in /etc (removable; reported under /etc)
    _w(os.path.join(etc, "systemd", "system", "nas-sync.timer"), timer_text("Sync the NAS", OnCalendar="*-*-* 04:00:00"))
    _w(os.path.join(etc, "systemd", "system", "nas-sync.service"), service_text("Sync the NAS", "/usr/local/bin/nas-sync"))
    t0 = _today(0, 0)
    system_units = {
        "logrotate.timer": {"UnitFileState": "enabled", "ActiveState": "active", "Next": int((t0 + 86400) * S),
                            "Last": int(t0 * S), "FragmentPath": os.path.join(sysd, "logrotate.timer")},
        "logrotate.service": {"ActiveState": "inactive", "SubState": "dead", "Result": "exit-code",
                              "ExecMainStatus": "1", "ExecMainStartTimestamp": "@%d" % t0,
                              "FragmentPath": os.path.join(sysd, "logrotate.service")},
        "fstrim.timer": {"UnitFileState": "enabled", "ActiveState": "active", "Next": int((now + 3 * 86400) * S),
                         "Last": int((now - 4 * 86400) * S), "FragmentPath": os.path.join(sysd, "fstrim.timer")},
        "fstrim.service": {"ActiveState": "inactive", "SubState": "dead", "ExecMainStartTimestamp": "",
                           "FragmentPath": os.path.join(sysd, "fstrim.service")},
        "nas-sync.timer": {"UnitFileState": "enabled", "ActiveState": "active", "Next": int((t0 + 86400 + 4 * 3600) * S),
                           "FragmentPath": "/etc/systemd/system/nas-sync.timer"},
        "nas-sync.service": {"ActiveState": "inactive", "SubState": "dead", "ExecMainStartTimestamp": "",
                             "FragmentPath": "/etc/systemd/system/nas-sync.service"},
    }
    # ---- journal
    ju = []
    for k in range(4):                      # sync-mail: three good runs, the newest failed (exit 2)
        ts = now - 300 - (3 - k) * 900
        ju.append(_j("sync-mail.service", "start", ts))
        if k < 3:
            ju.append(_j("sync-mail.service", "exit", ts + 1, EXIT_STATUS=0, EXIT_CODE="exited"))
            ju.append(_j("sync-mail.service", "done", ts + 2))
        else:
            ju.append(_j("sync-mail.service", "exit", ts + 1, EXIT_STATUS=2, EXIT_CODE="exited"))
            ju.append(_j("sync-mail.service", "result", ts + 1.5))
            ju.append(_j("sync-mail.service", "failed", ts + 2))
    ju.append(_j("backup-photos.service", "start", t3))
    ju.append(_j("backup-photos.service", "done", t3 + 60))
    ju.append(_j("long-job.service", "start", now - 120))
    ju.append({"MESSAGE": "copying file 7 of 9", "USER_UNIT": "long-job.service", "PRIORITY": "6",
               "_SYSTEMD_USER_UNIT": "long-job.service", "__REALTIME_TIMESTAMP": str(int((now - 60) * S))})
    js = [_j("logrotate.service", "start", t0, "system"),
          _j("logrotate.service", "exit", t0 + 1, "system", EXIT_STATUS=1, EXIT_CODE="exited"),
          _j("logrotate.service", "failed", t0 + 2, "system"),
          {"MESSAGE": "(root) CMD (cd / && run-parts --report /etc/cron.hourly)", "PRIORITY": "6",
           "_SYSTEMD_UNIT": "cron.service", "__REALTIME_TIMESTAMP": str(int((now - 1800) * S))}]
    # ---- cron
    crontab = ("# my crontab\nMAILTO=\"\"\n*/5 * * * * /usr/bin/true check-disk\n"
               "@reboot /usr/bin/echo hello\n")
    _w(os.path.join(etc, "crontab"), "SHELL=/bin/sh\n# m h dom mon dow user command\n"
       "17 * * * * root cd / && run-parts --report /etc/cron.hourly\n")
    os.makedirs(os.path.join(etc, "cron.d"), exist_ok=True)
    _w(os.path.join(etc, "cron.d", "e2scrub_all"), "# from the package\n30 3 * * 0 root test -e /run/systemd/system || "
       "SERVICE_MODE=1 /usr/lib/x86_64-linux-gnu/e2fsprogs/e2scrub_all_cron\n")
    # ---- autostart
    auto = os.path.join(cfg, "autostart")
    _w(os.path.join(auto, "clipboard.desktop"),
       "[Desktop Entry]\nType=Application\nName=Clipboard history\nComment=Keeps copied text\nExec=/usr/bin/true --clip %U\n")
    _w(os.path.join(auto, "old.desktop"), "[Desktop Entry]\nType=Application\nName=Old helper\nExec=/usr/bin/true\nHidden=true\n")
    _w(os.path.join(xdg, "autostart", "notes.desktop"),
       "[Desktop Entry]\nType=Application\nName=Notes\nExec=/usr/bin/true\nOnlyShowIn=GNOME;\n")
    _w(os.path.join(xdg, "autostart", "agent.desktop"),
       "[Desktop Entry]\nType=Application\nName=Policy agent\nExec=/usr/bin/true --agent\n")
    _w(os.path.join(xdg, "autostart", "old.desktop"),       # hidden by the user's own copy
       "[Desktop Entry]\nType=Application\nName=Old helper (system)\nExec=/usr/bin/true\n")

    state = {"user": {"units": user_units}, "system": {"units": system_units},
             "journal": {"user": ju, "system": js}, "crontab": crontab, "calls": [],
             "polkit": "allow", "packages": {"/etc/cron.d/e2scrub_all": "e2fsprogs",
                                             os.path.join(sysd, "logrotate.timer"): "logrotate"}}
    sp = os.path.join(base, "fake-state.json")
    with open(sp, "w") as f:
        json.dump(state, f, indent=1)
    return {"NFUA_TASKSCHED_BIN": bindir, "NFUA_TASKSCHED_FAKE": sp, "NFUA_TASKSCHED_ETC": etc,
            "XDG_CONFIG_DIRS": xdg, "XDG_CONFIG_HOME": cfg, "NFUA_TASKSCHED_UNIT_DIR": ud}


def state(env):
    import fcntl
    with open(env["NFUA_TASKSCHED_FAKE"] + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        with open(env["NFUA_TASKSCHED_FAKE"]) as f:
            return json.load(f)


def calls(env):
    return state(env)["calls"]


def changing_calls(env):
    verbs = {"start", "stop", "enable", "disable", "restart", "daemon-reload", "reload", "kill",
             "mask", "unmask", "edit", "set-property", "reset-failed"}
    out = []
    for c in calls(env):
        words = [w for w in c[1:] if not w.startswith("-")]
        if c[0] == "systemctl" and words and words[0] in verbs:
            out.append(c)
        if c[0] == "crontab" and c[1:] != ["-l"]:
            out.append(c)
        if c[0] == "systemd-run":
            out.append(c)
    return out


if __name__ == "__main__":                 # bash: eval "$(python3 tests/fixture.py BASE)"
    import shlex
    for k, v in build(sys.argv[1]).items():
        print("export %s=%s" % (k, shlex.quote(v)))
