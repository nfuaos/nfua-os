"""Command-line front end of the tray watcher (no Qt), run as
`watcher.py --status | --get KEY | --set KEY VALUE | --keys [--json] | --quit | --restart`
(also `nfua-eventviewer --status | --get | --set | --keys`: the viewer itself has no settings of its own).

--quit     ends the running watcher (SIGTERM to the PID in its lock file).
--restart  quit, wait, start a clean one as user unit `nfua-eventviewer-watcher` with the desktop
           session's environment (nfua_common.restart), wait until it runs.

--status   JSON on stdout: running + pid, inbox counts, every setting from watcher.json. Read-only.
--get KEY  the setting's current value as JSON.
--keys     the key table in the shell's common form (README form; --json: kind, default, limits for editors).
           Reads and writes no file, needs no display.
--set KEY VALUE   (or KEY=VALUE) validates, then writes this key only into watcher.json (nfua_common.config);
           a running watcher re-reads the file at once.  Lists: a,b or a JSON array; booleans on/off/true/false.
Through nfua_common.cli: exit 1 + one line on stderr for an unknown key or a bad value, 2 for wrong usage.
`hook` and `secret_files` are readable but not settable here: one runs a command, the other only
weakens redaction when changed; edit watcher.json by hand for those.
"""
import json
import os
import sys

import signal

import errorwatch as W
import oldnames
from nfua_common import cli, restart, theme

LEVELS = ("critical", "error", "warning")


class ReadOnly(cli.ReadOnly):
    """Shown by --status / --get with the file's value, refused by --set (with the reason); marked
    "read_only" in `--keys --json` (the library's ReadOnly)."""
    kind = "read-only"

    def __init__(self, default, why, help=""):
        super().__init__(default, why, help)

    def parse(self, value):
        raise cli.Bad("not settable from the command line (%s); edit %s" % (self.why, W.CONFIG))

    def effective(self, value):
        return value

    def takes(self):
        return "read-only here"


class Number(cli.Num):
    """cli.Num, but a whole number stays an int in the file (10, not 10.0), as before the library."""

    def parse(self, value):
        n = super().parse(value)
        return int(n) if float(n).is_integer() else n


def _json(value):
    return json.loads(value) if isinstance(value, str) and value.strip()[:1] in "[{" else value


def _levels(value):
    v = cli.Names([]).parse(value)
    if any(x not in LEVELS for x in v):
        raise ValueError("needs a list of " + ", ".join(LEVELS))
    return v


def _ignore(value):
    v = _json(value)
    if not isinstance(v, list):
        raise ValueError("needs a JSON list of {source, event_id?, contains?}")
    for r in v:
        if (not isinstance(r, dict) or not isinstance(r.get("source"), str) or not r["source"]
                or set(r) - {"source", "event_id", "contains"}
                or ("event_id" in r and (isinstance(r["event_id"], bool) or not isinstance(r["event_id"], int)))
                or ("contains" in r and not isinstance(r["contains"], str))):
            raise ValueError('each rule: {"source": text, "event_id": int?, "contains": text?}')
    return v


D = W.DEFAULTS
KEYS = {
    "badge_levels": cli.Custom(D["badge_levels"], _levels, "levels counted on the tray badge", "list of critical, error, warning"),
    "inbox_levels": cli.Custom(D["inbox_levels"], _levels, "levels written to the error-handler inbox", "list of critical, error, warning"),
    "show_icon": cli.Word(D["show_icon"], ("critical", "errors", "always"), "when the tray icon is visible"),
    "notify_critical": cli.Bool(D["notify_critical"], "desktop notification for Critical"),
    "dedup_minutes": Number(D["dedup_minutes"], 0, 1440, "same source + event ID within this = one event"),
    "inbox_per_hour": cli.Int(D["inbox_per_hour"], 0, 1000, "inbox rate limit"),
    "notify_per_hour": cli.Int(D["notify_per_hour"], 0, 1000, "notification rate limit"),
    "context_lines": cli.Int(D["context_lines"], 0, 1000, "journal lines around the event in an inbox file"),
    "context_delay_seconds": Number(D["context_delay_seconds"], 0, 300, "wait before collecting those lines"),
    "lookback_hours": Number(D["lookback_hours"], 0, 24 * 365, "catch-up window at start (applies at next start)"),
    "hook": ReadOnly(D["hook"], "runs a command", "command run with the inbox JSON path"),
    "secret_files": ReadOnly(D["secret_files"], "removing an entry weakens redaction", "files whose contents are always redacted"),
    "ignore": cli.Custom(D["ignore"], _ignore, "ignore rules (also from the viewer's right-click)", "JSON list of {source, event_id?, contains?}"),
    "ignore_selftest": cli.Bool(D["ignore_selftest"], "ignore the test suites' eventviewer-selftest* entries"),
    "ignore_automation_sessions": cli.Bool(D["ignore_automation_sessions"], "ignore errors of processes automation sessions run"),
}


def _pid_in(lock):
    try:
        with open(lock, encoding="utf-8") as f:
            pid = f.read().strip()
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            if pid.isdigit() and b"watcher.py" in f.read():
                return int(pid)
    except (OSError, ValueError):
        pass
    return None


def watcher_pids():
    """The watcher has no socket: it is found by its lock file (flock + pid); during the rename also by
    the lock file of the build before it (an old copy still running until the live switch restarts it)."""
    out = []
    for lock in (os.path.join(W.DATA, "watcher.lock"), oldnames.old_lock()):
        pid = _pid_in(lock) if lock else None
        if pid and pid not in out:
            out.append(pid)
    return out


def watcher_pid():
    pids = watcher_pids()
    return pids[0] if pids else None


def quit_watcher():
    """SIGTERM to the running watcher(s) (their clean-quit path), only to PIDs that really are watchers."""
    pids = watcher_pids()
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    return pids[0] if pids else None


def restart_watcher():
    """Quit the running watcher, wait until it is gone, start a clean one as the user unit
    `nfua-eventviewer-watcher` with the desktop session's environment (nfua_common.restart),
    wait until it holds its lock again."""
    script = os.path.join(os.path.dirname(os.path.realpath(__file__)), "watcher.py")
    ok, detail = restart.restart(["/usr/bin/python3", script], "nfua-eventviewer-watcher",
                                 quit=quit_watcher, alive=lambda: watcher_pid() is not None,
                                 description="Event Viewer tray watcher")
    print(("watcher restarted: " if ok else "watcher.py --restart: ") + str(detail),
          file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


def extra_status():
    counts = dict.fromkeys(W.STATUSES, 0)
    waiting = 0
    for eid, folder, _doc in W.entries():
        st = W.status_of(eid)[0]
        counts[st] = counts.get(st, 0) + 1
        waiting += folder == W.INBOX and st == "new"
    pid = watcher_pid()
    return {"app": "nfua-eventviewer-watcher", "running": pid is not None, "pid": pid or 0,
            "config": W.CONFIG, "config_exists": os.path.exists(W.CONFIG),
            "inbox": {"unhandled": waiting, "by_status": counts},
            "read_only_keys": sorted(k for k, v in KEYS.items() if isinstance(v, ReadOnly)),
            **theme.status_fields("shell", has_light=True),          # tray menu: shell mode
            "viewer_theme": theme.status_fields("apps", has_light=True)}   # Event Viewer window: app mode


def main(argv):
    """--status / --get KEY / --set KEY VALUE (or KEY=VALUE) through nfua_common.cli. The watcher
    re-reads watcher.json itself, so --set always writes the file (this key only)."""
    if argv[:1] != ["--keys"]:          # --keys reads no settings: nothing to copy first
        oldnames.migrate()              # once: --set must not write a new file before the old one is copied
    if argv == ["--restart"]:
        return restart_watcher()
    if argv == ["--quit"]:
        quit_watcher()
        return 0
    return cli.run_hooks(argv, "watcher.py", KEYS, sock=None, cfg=W.CONFIG, stopped=extra_status,
                         write=lambda key, value: W.change_config({key: value}), strict=True)
