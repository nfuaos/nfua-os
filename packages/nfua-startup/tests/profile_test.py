#!/usr/bin/env python3
"""Session profiles (profiles.py, run.py --profile) in the sandbox session (fake HOME, fake systemctl).

  * the hardware recommendation on stand-in roots (fake /proc/meminfo, /sys/class/drm, dpkg list),
    and on this PC's real read-only state (stays Full here);
  * list / show / status / --dry-run are read-only; apply asks first for essential items (exit 3,
    nothing changed) and backs up before it switches; undo puts the autostart files back byte for
    byte and the saved choices exactly (an absent choice absent again); chained applies undo one by one;
  * the footprint is measured from the sandbox's own processes;
  * the real autostart folder and the real NFUA Startup settings stay unchanged."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
RUN = os.path.join(APP, "run.py")
sys.path.insert(0, HERE)
sys.path.insert(0, APP)
from sandbox import Sandbox, REAL_HOME  # noqa: E402

import engine  # noqa: E402
import profiles  # noqa: E402

PASS = [0]
FAIL = []


def check(cond, what, detail=""):
    if cond:
        PASS[0] += 1
        print("  ok   " + what, flush=True)
    else:
        FAIL.append(what)
        print("  FAIL " + what + (("  " + str(detail)[-500:]) if detail else ""), flush=True)
    return cond


def digest(top):
    """sha256 over the names and bytes of every file under TOP (missing folder = '')."""
    if not os.path.isdir(top):
        return ""
    h = hashlib.sha256()
    for d, dirs, names in sorted(os.walk(top)):
        dirs.sort()
        for n in sorted(names):
            p = os.path.join(d, n)
            h.update(os.path.relpath(p, top).encode())
            try:
                h.update(open(p, "rb").read())
            except OSError:
                pass
    return h.hexdigest()


REAL_AUTOSTART = os.path.join(REAL_HOME, ".config", "autostart")
REAL_OWN = os.path.join(REAL_HOME, ".config", "nfua", "startup")


# ============================================================================== hardware (stand-ins)
def fake_root(top, name, mem_kb=None, outs=None, host=False):
    r = os.path.join(top, name)
    os.makedirs(os.path.join(r, "proc"))
    if mem_kb is not None:
        open(os.path.join(r, "proc", "meminfo"), "w").write(
            f"MemTotal:       {mem_kb} kB\nMemFree:         1000 kB\n")
    for conn, state in (outs or {}).items():
        d = os.path.join(r, "sys", "class", "drm", conn)
        os.makedirs(d)
        open(os.path.join(d, "status"), "w").write(state + "\n")
    if host:
        d = os.path.join(r, "var", "lib", "dpkg", "info")
        os.makedirs(d)
        open(os.path.join(d, profiles.STREAM_HOST_PACKAGES[0] + ".list"), "w").write("/usr/bin/x\n")
    return r


def t_recommend():
    top = tempfile.mkdtemp(prefix="nfua-startup-hw.")
    try:
        gb = 1024 * 1024
        one = {"card0-HDMI-A-1": "connected", "card0-DP-1": "disconnected"}
        none = {"card0-HDMI-A-1": "disconnected", "card0-DP-1": "disconnected"}
        cases = [("desktop 64 GB, a display", 64 * gb, one, False, "full"),
                 ("laptop 8 GB, a display", 8 * gb, {"card0-eDP-1": "connected"}, False, "full"),
                 ("laptop 4 GB", 4 * gb, {"card0-eDP-1": "connected"}, False, "low-ram"),
                 ("exactly 4.5 GB", profiles.LOW_RAM_KB, one, False, "low-ram"),
                 ("just over 4.5 GB", profiles.LOW_RAM_KB + 1, one, False, "full"),
                 ("server 16 GB, no display connected", 16 * gb, none, False, "headless"),
                 ("server 32 GB, a dummy display + streaming host", 32 * gb, one, True, "headless"),
                 ("4 GB server, nothing connected", 4 * gb, none, False, "headless"),
                 ("2 GB, no connector files (driver without mode setting)", 2 * gb, {}, False, "low-ram"),
                 ("64 GB, no connector files", 64 * gb, {}, False, "full"),
                 ("no meminfo at all", None, one, False, "full")]
        for i, (what, kb, outs, host, want) in enumerate(cases):
            r = profiles.recommend(fake_root(top, f"r{i}", kb, outs, host))
            check(r["profile"] == want, f"recommend: {what} -> {want}", r)
        r = profiles.recommend(fake_root(top, "h", 32 * gb, one, True))
        check(any("streaming host" in x for x in r["reasons"]) and r["stream_host"], "recommend: says why (streaming host)", r)
        # this PC's real state, read-only: a desktop with lots of memory and a display connected stays Full
        real = profiles.recommend("/")
        big = (real["mem_kb"] or 0) > profiles.LOW_RAM_KB
        shown = any(v == "connected" for v in real["outputs"].values()) or not real["outputs"]
        if big and shown and not real["stream_host"]:
            check(real["profile"] == "full", f"recommend: this PC's real state -> full ({'; '.join(real['reasons'])})", real)
        else:
            print(f"  (this PC's real state is not a desktop with a display: {real})")
    finally:
        if os.path.basename(top).startswith("nfua-startup-hw."):
            shutil.rmtree(top, ignore_errors=True)


# ============================================================================== sandbox
def cli(sb, *a, env=None):
    r = subprocess.run([sys.executable, RUN, *a], env=env or sb.env(), capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout, r.stderr


def tree(sb):
    """{path: bytes} of the sandbox's config folder (autostart files + NFUA Startup's config)."""
    out = {}
    for d, _dirs, names in os.walk(sb.config):
        for n in names:
            if n == ".lock":
                continue
            p = os.path.join(d, n)
            out[os.path.relpath(p, sb.config)] = open(p, "rb").read()
    return out


def autostart(sb):
    d = os.path.join(sb.config, "autostart")
    return {n: open(os.path.join(d, n), "rb").read() for n in sorted(os.listdir(d))}


def cfg(sb):
    return json.load(open(os.path.join(sb.app_config, "config.json")))


def disk(ids):
    e = engine.Engine(readonly=True)
    return {i: bool(e.enabled_on_disk(e.item(i))) for i in ids if i in {it["id"] for it in e.items}}


def t_sandbox(sb):
    # Ensure every profile-managed non-kept-off item starts enabled in the sandbox even if this PC
    # currently has one toggled off (e.g. nfua-sticky.desktop Hidden=true).
    managed_ids = {i for p in profiles.PROFILES.values() for i in p["off"] + p.get("was_off", [])}
    import catalog as cat_mod
    for d in cat_mod.ITEMS:
        if d["id"] in managed_ids and d.get("file"):
            p = os.path.join(sb.config, "autostart", os.path.basename(d["file"]))
            if os.path.isfile(p):
                txt = open(p, encoding="utf-8").read()
                if engine.is_hidden(txt):
                    open(p, "w", encoding="utf-8").write(engine.inifile.set_key(txt, engine.DE, "Hidden", None))
    e = engine.Engine()                      # first run: the defaults snapshot
    ids = [it["id"] for it in e.items]
    low = [i for i in profiles.PROFILES["low-ram"]["off"] if i in ids]
    head = [i for i in profiles.PROFILES["headless"]["off"] if i in ids]
    check(set(low) >= {"photoviewer", "snipdaemon", "explorer", "startmenu", "searchflyout",
                       "taskmgr", "nfua-osd"} and "nfua-cad" in low,
          f"sandbox: the Low-RAM items are present ({low})")
    # R2-15: Print must always work under Low-RAM: the 3 MB Print watcher stays on, only the
    # pre-loaded screenshot daemon is off; the watcher stays managed (an earlier Low-RAM turned it off)
    check("snipwatch" in ids and "snipwatch" not in low and "snipdaemon" in low,
          "low-ram: keeps the Snip Print watcher on, turns only the Snip daemon off", low)
    check("snipwatch" in profiles.managed(e) and profiles.target(e, "low-ram")["snipwatch"] is True,
          "low-ram: the Print watcher is still managed, its Low-RAM target is on")
    check({"searchd", "nfua-desktop", "photoviewer", "eventwatcher"} <= set(head), f"sandbox: the headless items are present ({head})")
    check(all(disk(low + head).values()), "sandbox: every profile item starts on (Full)")

    # ---- read-only words
    before = tree(sb)
    for a in (["--profile", "list"], ["--profile", "list", "--json"], ["--profile", "status"], ["--profile", "status", "--json"],
              ["--profile", "show", "low-ram"], ["--profile", "show", "Headless", "--json"], ["--status", "--json"],
              ["--profile", "apply", "low-ram", "--dry-run"], ["--profile", "apply", "headless", "--dry-run", "--yes"]):
        rc, out, err = cli(sb, *a)
        check(rc == 0, "cli: " + " ".join(a) + " exit 0", (rc, err[-300:]))
    check(tree(sb) == before, "cli: list / show / status / --dry-run wrote nothing")
    rc, out, _ = cli(sb, "--profile", "status", "--json")
    st = json.loads(out)
    check(st["current"] == "full" and st["undo"] is None and st["backups"] == 0, "status: Full, nothing to undo", st)
    rc, out, _ = cli(sb, "--status", "--json")
    pf = json.loads(out).get("profile") or {}
    check(pf.get("current") == "full" and pf.get("recommended") in profiles.PROFILES, "--status --json carries the profile", pf)
    rc, out, _ = cli(sb, "--profile", "show", "low-ram", "--json")
    d = json.loads(out)
    check(set(d["changes"]) == set(low) and not any(d["changes"].values()), "show low-ram: turns exactly its items off", d["changes"])
    check(any("H-40" in n for n in d["notes"]) and any("memory or index size" in n for n in d["notes"]),
          "show low-ram: Phone Link left alone (H-40), search memory cap reported as missing", d["notes"])
    asks = {r["id"] for r in d["items"] if r["asks"]}
    check("nfua-cad" in asks and "photoviewer" not in asks, "show low-ram: the essential Ctrl+Alt+Del item asks first", asks)
    rc, out, _ = cli(sb, "--profile", "apply", "low-ram", "--dry-run")
    check("nfua-cad" in out and "asks first" in out and "nothing changed" in out, "dry run lists the changes and the asks", out)

    # ---- footprint: the sandbox's stand-in daemons are measured
    fp = profiles.footprints(engine.Engine(readonly=True))
    check(fp["photoviewer"]["how"] == "measured" and fp["photoviewer"]["mem"] > 0,
          f"footprint: a running item is measured ({fp['photoviewer']})")
    rc, out, _ = cli(sb, "--profile", "list", "--json")
    est = {p["id"]: p["estimate"] for p in json.loads(out)["profiles"]}
    check(est["low-ram"]["mb"] < est["full"]["mb"] and est["headless"]["mb"] < est["full"]["mb"]
          and est["full"]["mb"] == est["full"]["now_mb"] and est["low-ram"]["target_mb"] == 600,
          "footprint: Low-RAM and Headless estimate below Full; Full = now", est)

    # ---- apply asks first (essential), nothing changed
    before = tree(sb)
    rc, out, err = cli(sb, "--profile", "apply", "low-ram")
    check(rc == 3 and "--yes" in err and "nfua-cad" in err, "apply low-ram without --yes: refused (exit 3), says why", (rc, err[-300:]))
    check(tree(sb) == before, "refused apply changed nothing (files and config)")

    # ---- a choice saved before the apply (photoviewer off), then Full + Low-RAM chains
    as0 = autostart(sb)
    c0 = cfg(sb)
    rc, out, err = cli(sb, "--set", "photoviewer", "off")
    check(rc == 0 and cfg(sb)["choices"].get("photoviewer") is False, "a saved choice before any profile (photoviewer off)", err)
    as1, c1 = autostart(sb), cfg(sb)
    rc, out, err = cli(sb, "--profile", "status")
    check(rc == 0 and "current profile: custom" in out, "status: custom after a hand change", out)
    rc, out, err = cli(sb, "--profile", "apply", "low-ram", "--yes")
    check(rc == 0, "apply low-ram --yes: exit 0", (rc, err[-300:]))
    now = disk(low + head)
    check(not any(now[i] for i in low), "low-ram: its items are off on disk", now)
    check(all(now[i] for i in head if i not in low), "low-ram: the other profile items stay on", now)
    c2 = cfg(sb)
    check(c2.get("profile") == "low-ram" and len(c2.get("profile_backups", [])) == 1, "low-ram: recorded with one backup")
    bk = c2["profile_backups"][0]
    check(bk["items"]["photoviewer"] == {"on": False, "choice": False, "had_choice": True} and
          bk["items"]["explorer"]["had_choice"] is False and bk["items"]["explorer"]["on"] is True,
          "backup: on-disk state + saved choice (or its absence) per item", bk["items"].get("explorer"))
    for i in low:
        f = engine.Engine(readonly=True).item(i)["file"]
        check(b"Hidden=true" in open(f, "rb").read(), f"low-ram: {i} autostart file has Hidden=true")
    check(disk(["snipwatch"])["snipwatch"] and not disk(["snipdaemon"])["snipdaemon"],
          "low-ram: the Print watcher is on at login, the Snip daemon off")
    for keep in ("nfua-taskbar", "nfua-power", "nfua-lockscreen", "nfua-phonelink", "clipboard", "actioncenter",
                 "snipwatch", "nfua-overlay"):
        n = os.path.basename(engine.Engine(readonly=True).item(keep)["file"]) if keep in ids else None
        if n:
            check(autostart(sb)[n] == as1[n], f"low-ram: {keep} untouched")
    rc, out, _ = cli(sb, "--profile", "status", "--json")
    st = json.loads(out)
    check(st["current"] == "low-ram" and st["undo"]["to"] == "custom", "status: Low-RAM, undo goes back to the custom state", st)
    # login: the turned-off helpers no longer start, the rest does
    sb.login(check=True)
    running = " ".join(" ".join(a) for _p, a in sb.procs())
    check("nfua-photoviewer/run.py" not in running and "nfua-explorer/run.py" not in running
          and "nfua-startmenu.py" not in running,
          "after re-login: Photo Viewer / Explorer / Start menu background not started")
    check("nfua-taskbar" in running or "taskbar.py" in running, "after re-login: the taskbar still starts")

    # ---- chain: headless on top, then undo twice
    rc, out, err = cli(sb, "--profile", "apply", "headless")
    check(rc == 3 and "nfua-desktop" in err, "apply headless: the essential desktop asks first", (rc, err[-300:]))
    as_low, c_low = autostart(sb), cfg(sb)
    rc, out, err = cli(sb, "--profile", "apply", "headless", "--yes")
    check(rc == 0, "apply headless --yes: exit 0", err[-300:])
    now = disk(low + head)
    check(not any(now[i] for i in head), "headless: its items are off", now)
    check(all(now[i] for i in low if i not in head), "headless: the Low-RAM-only items are back on (a profile is a whole state)", now)
    check(len(cfg(sb)["profile_backups"]) == 2 and cfg(sb)["profile"] == "headless", "headless: second backup on the stack")
    rc, out, err = cli(sb, "--profile", "undo")
    check(rc == 3 and "nfua-cad" in err, "undo to Low-RAM turns Ctrl+Alt+Del off again: asks first", (rc, err[-200:]))
    rc, out, err = cli(sb, "--profile", "undo", "--yes")
    check(rc == 0, "undo --yes: exit 0", err[-300:])
    check(autostart(sb) == as_low, "undo: autostart files byte-identical to the Low-RAM state",
          [n for n in as_low if autostart(sb).get(n) != as_low[n]])
    c = cfg(sb)
    check(c["choices"] == c_low["choices"] and c.get("profile") == "low-ram" and len(c["profile_backups"]) == 1,
          "undo: choices exactly as before, back to Low-RAM, one backup left")
    rc, out, err = cli(sb, "--profile", "undo")
    check(rc == 0, "undo of Low-RAM turns things on only: no ask, exit 0", (rc, err[-300:]))
    check(autostart(sb) == as1, "undo: autostart files byte-identical to before the first apply",
          [n for n in as1 if autostart(sb).get(n) != as1[n]])
    c = cfg(sb)
    check(c["choices"] == c1["choices"] and "explorer" not in c["choices"] and c["choices"].get("photoviewer") is False,
          "undo: the saved choices exactly as before (photoviewer off kept, no new choices)", c["choices"])
    check(not c.get("profile_backups") and "profile" not in c, "undo: no backup left, no profile recorded")
    rc, out, err = cli(sb, "--profile", "undo", "--yes")
    check(rc == 1 and "nothing to undo" in err, "undo with no backup: exit 1, says so", (rc, err))

    # ---- Full puts the hand choice back to the default; undo restores it
    rc, out, err = cli(sb, "--profile", "apply", "full")
    check(rc == 0 and disk(["photoviewer"])["photoviewer"], "apply full: photoviewer back on (default)", err[-200:])
    rc, out, err = cli(sb, "--profile", "undo")
    check(rc == 0 and not disk(["photoviewer"])["photoviewer"] and cfg(sb)["choices"].get("photoviewer") is False,
          "undo full: photoviewer off again with its saved choice")
    rc, out, err = cli(sb, "--profile", "apply", "full")
    rc2, out2, _ = cli(sb, "--profile", "apply", "full")
    check(rc2 == 0 and "already in place" in out2, "apply full twice: the second changes nothing", out2)
    cli(sb, "--set", "photoviewer", "on")
    # back to the very start: undo every backup left, then restore defaults
    while cfg(sb).get("profile_backups"):
        cli(sb, "--profile", "undo", "--yes")
    engine.Engine().restore_defaults()
    check(autostart(sb) == as0, "restore defaults: autostart files as at the start")
    t_migration(sb, as0, low)

    # ---- usage errors never open a window (QT_QPA_PLATFORM=xcb with no DISPLAY: a window would abort)
    env = dict(sb.env(), QT_QPA_PLATFORM="xcb")
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    for bad in (["--profile"], ["--profile", "bogus"], ["--profile", "apply"], ["--profile", "apply", "nope"],
                ["--profile", "show"], ["--profile", "list", "--yes"], ["--profile", "status", "x"], ["--dry-run"],
                ["--profile", "undo", "--json", "x"]):
        rc, out, err = cli(sb, *bad, env=env)
        check(rc == 2, "usage error exits 2, no window: " + " ".join(bad), (rc, err[-200:]))
    rc, out, err = cli(sb, "--help", env=env)
    check(rc == 0 and "--profile apply NAME" in out, "--help lists --profile", out[-300:])


def t_migration(sb, as0, low):
    """N-10: a machine that applied an earlier named profile auto-reconciles it on `--check` when
    only `was_off` items or newly-added `off` items differ (without overriding manual `--set` choices)."""
    sw = os.path.basename(engine.Engine(readonly=True).item("snipwatch")["file"])
    cut = profiles.PROFILES["low-ram"]
    saved = (list(cut["off"]), list(cut.get("was_off", [])))
    try:                                         # 1. old Low-RAM (Print watcher off, no profile_target)
        cut["off"] = saved[0] + ["snipwatch"]
        cut["was_off"] = []
        profiles.apply(engine.Engine(), "low-ram")
        c = cfg(sb)
        c.pop("profile_target", None)
        json.dump(c, open(os.path.join(sb.app_config, "config.json"), "w"))
    finally:
        cut["off"], cut["was_off"] = saved
    old_state = autostart(sb)
    check(b"Hidden=true" in old_state[sw] and cfg(sb)["choices"].get("snipwatch") is False
          and cfg(sb).get("profile") == "low-ram", "migration: stand-in of an old Low-RAM machine (Print watcher off)")
    rc, out, _ = cli(sb, "--profile", "status", "--json")
    st = json.loads(out)
    check(st["current"] == "custom" and st["applied"] == "low-ram"
          and st["outdated"] == {"profile": "low-ram", "items": ["snipwatch"]},
          "migration: status says Low-RAM is out of date (only the Print watcher)", st)
    rc, out, _ = cli(sb, "--profile", "status")
    check("apply it again" in out and "Snip Print watcher" in out, "migration: status text says to apply it again", out)
    rc, out, _ = cli(sb, "--status", "--json")
    check((json.loads(out).get("profile") or {}).get("outdated", {}).get("items") == ["snipwatch"],
          "migration: --status --json carries it too")
    rc, out, _ = cli(sb, "--profile", "show", "low-ram", "--json")
    check(json.loads(out)["changes"] == {"snipwatch": True}, "migration: show low-ram = exactly the watcher back on", out[-300:])
    sb.login(check=True)                       # login check auto-reapplies outdated profile
    now = autostart(sb)
    check(now[sw] == as0[sw] and cfg(sb)["choices"].get("snipwatch") is True,
          "migration: login check auto-reapplied Print watcher back on")
    check(not any(disk(low).values()), "migration: the other Low-RAM items stay off")
    rc, out, _ = cli(sb, "--profile", "status", "--json")
    st = json.loads(out)
    check(st["current"] == "low-ram" and st["outdated"] is None, "migration: Low-RAM is current again after login check", st)
    rc, out, err = cli(sb, "--profile", "undo", "--yes")
    check(rc == 0 and autostart(sb) == as0, "migration: undo goes all the way back to before Low-RAM", err[-200:])

    # 2. Newly-added `off` item (e.g. nfua-presets added to Low-RAM after it was applied)
    if "nfua-presets" in {it["id"] for it in engine.Engine(readonly=True).items}:
        pr_file = os.path.basename(engine.Engine(readonly=True).item("nfua-presets")["file"])
        try:
            cut["off"] = [i for i in saved[0] if i != "nfua-presets"]
            profiles.apply(engine.Engine(), "low-ram")
        finally:
            cut["off"] = saved[0]
        check(disk(["nfua-presets"])["nfua-presets"], "new-item migration: nfua-presets started on before profile update")
        rc, out, _ = cli(sb, "--profile", "status", "--json")
        st = json.loads(out)
        check(st["current"] == "custom" and st["applied"] == "low-ram"
              and st["outdated"] == {"profile": "low-ram", "items": ["nfua-presets"]},
              "new-item migration: status flags newly-added item as outdated", st)
        sb.login(check=True)
        check(not disk(["nfua-presets"])["nfua-presets"] and b"Hidden=true" in autostart(sb)[pr_file],
              "new-item migration: login check auto-turns off newly-added Low-RAM item")
        st = json.loads(cli(sb, "--profile", "status", "--json")[1])
        check(st["current"] == "low-ram" and st["outdated"] is None and st["backups"] == 1,
              "new-item migration: current is low-ram again with 1 backup", st)

        # 3. Manual --set override is NOT overwritten by auto-reconcile
        cli(sb, "--set", "explorer", "on")
        cli(sb, "--set", "snipwatch", "off")
        st = json.loads(cli(sb, "--profile", "status", "--json")[1])
        check(st["current"] == "custom" and st["outdated"] is None,
              "manual override: current is custom and not outdated", st)
        sb.login(check=True)
        check(disk(["explorer"])["explorer"] and not disk(["snipwatch"])["snipwatch"],
              "manual override: login check preserves manual --set choices")
        cli(sb, "--profile", "undo", "--yes")
        check(autostart(sb) == as0, "new-item migration: undo restores pre-profile state including newly-added item")

    while cfg(sb).get("profile_backups"):
        cli(sb, "--profile", "undo", "--yes")
    engine.Engine().restore_defaults()
    check(autostart(sb) == as0, "migration: back to the start")


def t_this_pc():
    """This PC (Full, never a profile applied) changes nothing: its real autostart folder and NFUA
    Startup config are copied to a throwaway HOME and read with a read-only engine."""
    env_backup = dict(os.environ)
    home = tempfile.mkdtemp(prefix="nfua-startup-thispc-", dir=os.path.join(REAL_HOME, ".cache"))
    try:
        cfgd = os.path.join(home, ".config")
        shutil.copytree(REAL_AUTOSTART, os.path.join(cfgd, "autostart"), symlinks=True)
        own = os.path.join(cfgd, "nfua", "startup")
        os.makedirs(own)
        for n in ("config.json", "catalog.json"):
            if os.path.exists(os.path.join(REAL_OWN, n)):
                shutil.copy(os.path.join(REAL_OWN, n), os.path.join(own, n))
        os.makedirs(os.path.join(home, ".local"))
        os.symlink(os.path.join(REAL_HOME, ".local", "bin"), os.path.join(home, ".local", "bin"))
        for k in list(os.environ):
            if k.startswith("NFUA_STARTUP"):
                del os.environ[k]
        env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=cfgd, XDG_DATA_HOME=os.path.join(home, ".local", "share"),
                   XDG_CACHE_HOME=os.path.join(home, ".cache"))
        e = engine.Engine(env=env, readonly=True)
        st = profiles.status(e)
        if st["applied"] not in (None, "full") or profiles.recommend("/")["profile"] != "full":
            print(f"  (this PC is not on Full: {st})")
            return
        check(st["current"] == "full" and st["outdated"] is None and profiles.changes_for(e, "full") == {},
              "this PC (read only): Full, nothing to change, not out of date", st)
        if "snipwatch" in profiles.managed(e):
            check(profiles.disk_state(e)["snipwatch"] and profiles.target(e, "full")["snipwatch"],
                  "this PC (read only): the Print watcher is on and Full keeps it on")
        check(all(c["argv"][0] == "systemctl" and c["argv"][2] == "show" for c in e.run.log),
              "this PC (read only): only `systemctl show` ran")
    finally:
        os.environ.clear()
        os.environ.update(env_backup)
        if os.path.basename(home).startswith("nfua-startup-thispc-"):
            shutil.rmtree(home, ignore_errors=True)


def main():
    real_as, real_own = digest(REAL_AUTOSTART), digest(REAL_OWN)
    print("== hardware recommendation (stand-in roots, this PC read-only)")
    try:
        t_recommend()
    except Exception:
        traceback.print_exc()
        check(False, "recommend crashed")
    print("== this PC (read only, a throwaway copy)")
    try:
        t_this_pc()
    except Exception:
        traceback.print_exc()
        check(False, "this PC check crashed")
    sb = Sandbox()
    print(f"== sandbox {sb.root}")
    try:
        sb.enter()
        sb.login(check=False)
        t_sandbox(sb)
    except Exception:
        traceback.print_exc()
        check(False, "sandbox part crashed")
    finally:
        sb.leave()
        leaks = sb.cleanup()
    check(not leaks, f"nothing outlives the test {leaks[:3]}")
    check(digest(REAL_AUTOSTART) == real_as, "the real autostart folder is unchanged")
    check(digest(REAL_OWN) == real_own, "the real NFUA Startup settings are unchanged")
    print("profile: %d passed, %d failed" % (PASS[0], len(FAIL)))
    for f in FAIL:
        print("  FAILED:", f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
