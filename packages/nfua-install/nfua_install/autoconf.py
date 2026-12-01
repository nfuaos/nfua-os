"""`nfua-install --updates auto ...`: the automatic-updates switch (user side). Reads the root-owned settings
and the timer's state; changes go through the helper's SetAuto (password every time).

    auto [get]                    the state (JSON with --json)
    auto on | off                 switch them on or off (the other settings stay)
    auto set KEY=VALUE ...        enabled schedule day time what mode keep_sets (autocfg); one password for all
"""

import json
import os
import subprocess

from nfua_common import paths
from nfua_install import autocfg, names


def root():
    return paths.test_env("NFUA_INSTALL_ROOT")


def _timer_enabled():
    try:
        r = subprocess.run(["systemctl", "is-enabled", autocfg.TIMER], stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, text=True, timeout=10)
        return r.stdout.strip() == "enabled"
    except (OSError, subprocess.TimeoutExpired):
        return False


def last_run():
    try:
        with open(root() + autocfg.STATE_DIR + "/last.json", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def runs(limit=50):
    try:
        with open(root() + autocfg.STATE_DIR + "/runs.jsonl", encoding="utf-8") as f:
            rows = [json.loads(l) for l in f if l.strip()]
    except (OSError, ValueError):
        return []
    return rows[::-1][:limit]


def state():
    """{"enabled", "installed", "schedule", "day" (0 = Monday), "time", "what", "mode", "keep_sets",
    "timer": {"enabled", "next"}, "last_run"}."""
    cfg = autocfg.load(root())
    installed = autocfg.timer_installed(root())
    on = installed and _timer_enabled()
    out = dict(cfg)
    out["installed"] = installed
    out["timer"] = {"enabled": on, "next": autocfg.next_run(cfg) if (on and cfg["enabled"]) else None}
    out["last_run"] = last_run()
    return out


def parse(pos):
    """The settings a command line asks for: {} for get; raises autocfg.Invalid / ValueError."""
    if not pos or pos in (["get"], ["--get"]):
        return None
    if pos == ["on"]:
        return {"enabled": True}
    if pos == ["off"]:
        return {"enabled": False}
    if pos[0] in ("set", "--set") and len(pos) > 1:
        out = {}
        for kv in pos[1:]:
            k, eq, v = kv.partition("=")
            if not eq or k not in autocfg.DEFAULTS:
                raise autocfg.Invalid("not a setting: %s (keys: %s)" % (kv, " ".join(autocfg.DEFAULTS)))
            out[k] = autocfg.parse_value(k, v)
        return out
    raise ValueError("usage")


def main(pos, out, js):
    from nfua_install import client, updates
    try:
        want = parse(pos)
    except autocfg.Invalid as e:
        out("error", "", None, str(e), kind="Invalid")
        return updates.EXIT_USAGE
    except ValueError:
        return updates._usage()
    if want is None:
        st = state()
        if js:
            print(json.dumps(st, indent=1))
        else:
            print("Automatic updates: %s (%s at %s%s, %s, %s)" % (
                "on" if st["enabled"] else "off", st["schedule"], st["time"],
                " on %s" % autocfg.DAYS[st["day"]] if st["schedule"] == "weekly" else "", st["what"], st["mode"]))
            lr = st["last_run"]
            if lr:
                print("Last run: %s: %s%s" % (updates._t(lr.get("time")), lr.get("result"),
                                             " (%s)" % lr["reason"] if lr.get("reason") else ""))
        return updates.EXIT_OK
    try:
        full = autocfg.check(want, autocfg.load(root()))
    except autocfg.Invalid as e:
        out("error", "", None, str(e), kind="Invalid")
        return updates.EXIT_USAGE
    rc = updates.refused_here(out)
    if rc is not None:
        return rc
    if not client.at_least(client.helper_version(), names.HELPER_FOR["auto"]):
        out("error", "", None, client.WORDS["Outdated"], kind="Outdated")
        return updates.EXIT_REFUSED
    r = updates.Runner(out)
    out("start", "", None, "Changing automatic updates")
    try:
        res = r.run("SetAuto", {"settings": want})
    except Exception as e:
        return updates._error(out, e)
    st = state()
    try:
        from nfua_install import makerauto
        makerauto.sync(st)                                # makers' updates follow automatic updates (user timer)
    except Exception:
        pass
    if res.get("ok"):
        out("done", "", 100, "Automatic updates are %s" % ("on" if full["enabled"] else "off"), ok=True, auto=st)
        return updates.EXIT_OK
    out("error", "", None, "The timer could not be switched (%s)" % res.get("note", ""), kind="Failed", auto=st)
    return updates.EXIT_FAILED
