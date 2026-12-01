#!/usr/bin/env python3
"""NFUA Startup on the distro (NFUA OS M3): the packaged layout in a sandbox (fake HOME, fake systemctl,
a stand-in system root with /etc/xdg/xdg-nfua/autostart and /usr/bin wrappers, XDG_CONFIG_DIRS as the
NFUA session sets it, an EMPTY ~/.config/autostart like a fresh user's).

  * every packaged entry of a catalog item counts as installed and on; an uncatalogued packaged entry
    is listed under "Other"; the PC-only rows (session target, kept-off system entries) are not;
  * `--profile status --json` of a fresh user says "never chose" (what nfua-session-start reads);
  * `--profile apply low-ram` asks first (exit 3, nothing written), with --yes it switches the
    Low-RAM set off as Hidden=true copies of the packaged entries in ~/.config/autostart (the system
    files unchanged); the effective sign-in set (XDG rules, as xfce4-session reads them) lacks exactly
    those; `--profile undo` removes the copies again (the folder as before, the choices exact);
  * searchd switches the nfua-search-service entry (no `systemctl --user disable`), its daemon is found;
  * edge-grab: the package's nfua-edge-grab.desktop here, this PC's edge-grab.desktop in the PC layout;
  * a user's own file for a packaged name keeps its own text; the login check re-writes a copy that
    was removed behind its back; a ~/.local/bin command missing here resolves to the package's;
  * the real autostart folder and the real NFUA Startup settings are unchanged."""
import hashlib
import json
import os
import subprocess
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
RUN = os.path.join(APP, "run.py")
sys.path.insert(0, HERE)
sys.path.insert(0, APP)
import sandbox as sbmod  # noqa: E402
from sandbox import Sandbox, REAL_HOME, DUMMY_DAEMON  # noqa: E402

import engine  # noqa: E402
import profiles  # noqa: E402

PASS = [0]
FAIL = []
REAL_AUTOSTART = os.path.join(REAL_HOME, ".config", "autostart")
REAL_OWN = os.path.join(REAL_HOME, ".config", "nfua", "startup")
SESSION = "/etc/xdg/xdg-nfua"

# the NFUA session's packaged entries as the wave 1 packages stage them (Stage.autostart keys), plus the
# later waves' names the catalog expects; nfua-welcome stands for an entry no catalog item names
PACKAGED = {
    "nfua-startmenu.desktop": ("Start menu (background)", "nfua-startmenu --restart"),
    "nfua-explorer-background.desktop": ("File Explorer (background)", "nfua-explorer --background"),
    "nfua-explorer-fmproxy.desktop": ("File manager service", "nfua-explorer --fmproxy"),
    "nfua-photoviewer-background.desktop": ("Photo Viewer (background)", "nfua-photoviewer --background"),
    "nfua-search-flyout.desktop": ("Search flyout", "/usr/bin/python3 /usr/lib/nfua/nfua-search/run.py --daemon"),
    "nfua-search-service.desktop": ("Search index service", "systemctl --user start nfua-search.service"),
    "nfua-taskmgr.desktop": ("Task Manager (background)", "nfua-taskmgr --hidden"),
    "nfua-alttab.desktop": ("Task switcher (Alt+Tab)", "nfua-alttab --daemon"),
    "nfua-clipboard.desktop": ("Clipboard history", "nfua-clipboard --daemon"),
    "nfua-actioncenter.desktop": ("Notification center", "nfua-actioncenter"),
    "nfua-eventviewer-watcher.desktop": ("Event Viewer watcher", "nfua-eventviewer-watcher"),
    "snip-daemon.desktop": ("Screenshot tool (Print, Win+Shift+S)", "nfua-snip --start-daemon"),
    "snip-print-watch.desktop": ("Print key for the screenshot tool", "/usr/lib/nfua/nfua-snip/snip-print-watch"),
    "nfua-osd.desktop": ("Volume and brightness indicator", "nfua-osd --daemon"),
    "nfua-cad.desktop": ("Ctrl+Alt+Del screen", "nfua-cad --daemon"),
    "nfua-power.desktop": ("Power Options (power button handler)", "nfua-power --start"),
    "nfua-lockscreen.desktop": ("Lock screen", "nfua-lockscreen --daemon"),
    "nfua-keys.desktop": ("Win key opens Start", "nfua-keys --start"),
    "nfua-network-agent.desktop": ("Network password agent", "nfua-network --agent"),
    "nfua-games.desktop": ("Game Library: Steam setup", "nfua-games --steam-watch --start"),
    "nfua-presets.desktop": ("Performance Presets wheel", "nfua-presets --daemon"),
    "nfua-sticky.desktop": ("Sticky Notes", "nfua-sticky --restore"),
    "nfua-overlay.desktop": ("NFUA Overlay", "nfua-overlay --key-helper"),
    "nfua-taskbar.desktop": ("Taskbar", "nfua-taskbar"),
    "nfua-desktop.desktop": ("Desktop", "nfua-desktop"),
    "nfua-edge-grab.desktop": ("Window edge resize and snapping", "nfua-edge-grab --start"),
    "nfua-welcome.desktop": ("Welcome (first sign-in)", "nfua-welcome --first-sign-in"),
    "nfua-startup-check.desktop": ("NFUA Startup login check", "nfua-startup --check"),
}
WRAPPERS = {    # /usr/bin commands the catalog names in ~/.local/bin on a development PC
    "nfua-snip": '#!/bin/sh\nexec /usr/bin/python3 /usr/lib/nfua/nfua-snip/snip.py "$@"\n',
    "nfua-lockscreen": '#!/bin/sh\nexec /usr/bin/python3 /usr/lib/nfua/nfua-lockscreen/nfua-lockscreen "$@"\n',
    "nfua-taskmgr": "\x7fELF stand-in for a compiled program\n",
}


def check(cond, what, detail=""):
    if cond:
        PASS[0] += 1
        print("  ok   " + what, flush=True)
    else:
        FAIL.append(what)
        print("  FAIL " + what + (("  " + str(detail)[-600:]) if detail else ""), flush=True)
    return cond


def digest(top):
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


def entry(name, cmd):
    """An autostart entry as nfua_common.installer.Stage.autostart writes it."""
    return ("[Desktop Entry]\nType=Application\nNoDisplay=true\nStartupNotify=false\nOnlyShowIn=XFCE;\n"
            f"Name={name}\nExec={cmd}\n")


class DistroSandbox(Sandbox):
    """A fresh user on the distro: no autostart file of their own, the packages' entries in the
    stand-in system root, the shell apps' code under a stand-in /usr/lib/nfua."""

    def _populate(self):
        for name, src in (("systemctl", sbmod.FAKE_SYSTEMCTL), ("sudo", sbmod.FAKE_SUDO),
                          ("systemd-run", sbmod.FAKE_SYSTEMD_RUN)):
            p = os.path.join(self.bin, name)
            open(p, "w").write(src)
            os.chmod(p, 0o755)
        os.symlink("/usr/bin/python3", os.path.join(self.bin, "python3"))
        self.projects = os.path.join(self.root, "usr-lib-nfua")       # stands for /usr/lib/nfua
        self.app_config = os.path.join(self.config, "nfua", "startup")
        self.sysroot = os.path.join(self.root, "sysroot")
        auto = os.path.join(self.sysroot, SESSION.lstrip("/"), "autostart")
        os.makedirs(auto)
        os.makedirs(os.path.join(self.sysroot, "etc/xdg/autostart"))
        os.makedirs(os.path.join(self.sysroot, "usr/bin"))
        for n, (title, cmd) in PACKAGED.items():
            open(os.path.join(auto, n), "w").write(entry(title, cmd))
        for n, text in WRAPPERS.items():
            p = os.path.join(self.sysroot, "usr/bin", n)
            open(p, "w").write(text)
            os.chmod(p, 0o755)
        d = os.path.join(self.projects, "nfua-search")
        os.makedirs(d)
        open(os.path.join(d, "searchd.py"), "w").write(DUMMY_DAEMON)
        # the packaged search unit has no [Install]: systemctl says "static"
        json.dump({"user": {"nfua-search.service": {"static": True}}, "system": {}}, open(self.state, "w"))

    def env(self):
        e = super().env()
        e.update(XDG_CONFIG_DIRS=SESSION + ":/etc/xdg", XDG_CURRENT_DESKTOP="NFUA:XFCE")
        return e


def cli(sb, *a):
    r = subprocess.run([sys.executable, RUN, *a], env=sb.env(), capture_output=True, text=True, timeout=90)
    return r.returncode, r.stdout, r.stderr


def user_autostart(sb):
    d = os.path.join(sb.config, "autostart")
    return {n: open(os.path.join(d, n)).read() for n in sorted(os.listdir(d))} if os.path.isdir(d) else {}


def effective(sb):
    """The names xfce4-session starts at sign-in (XDG autostart rules): every name in the user's folder
    and in each $XDG_CONFIG_DIRS/autostart, the first folder that has a name decides; Hidden=true or
    an OnlyShowIn without XFCE = not started."""
    dirs = [os.path.join(sb.config, "autostart")] + [os.path.join(sb.sysroot, d.lstrip("/"), "autostart")
                                                     for d in sb.env()["XDG_CONFIG_DIRS"].split(":")]
    seen, out = set(), set()
    for d in dirs:
        for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            if n in seen:
                continue
            seen.add(n)
            text = open(os.path.join(d, n)).read()
            if engine.is_hidden(text) or not engine.show_in(text, ["NFUA", "XFCE"])[0]:
                continue
            out.add(n)
    return out


def t_distro(sb):
    sysdig = digest(sb.sysroot)
    rc, out, err = cli(sb, "--status", "--json")
    check(rc == 0, "status --json exits 0", err[-400:])
    st = json.loads(out) if rc == 0 else {"items": [], "hidden": []}
    rows = {r["id"]: r for r in st["items"]}
    catalogued = ["startmenu", "explorer", "fmproxy", "photoviewer", "searchflyout", "searchd", "taskmgr", "alttab",
                  "clipboard", "actioncenter", "eventwatcher", "snipdaemon", "snipwatch", "nfua-osd", "nfua-cad",
                  "nfua-power", "nfua-lockscreen", "nfua-keys", "nfua-network-agent", "nfua-games-steam-watch",
                  "nfua-presets", "nfua-sticky", "nfua-overlay", "nfua-taskbar", "nfua-desktop",
                  "nfua-edge-grab"]
    check([i for i in catalogued if i not in rows] == [], "every packaged entry of a catalog item is listed",
          sorted(rows))
    check(all(rows[i]["on"] for i in catalogued if i in rows), "packaged entries count as on",
          [i for i in catalogued if i in rows and not rows[i]["on"]])
    check(rows.get("searchd", {}).get("kind") == "xdg", "searchd is the nfua-search-service entry here", rows.get("searchd"))
    check("other:nfua-welcome" in rows and rows["other:nfua-welcome"]["group"] == "Other",
          "an uncatalogued packaged entry is listed under Other")
    check("other:nfua-startup-check" not in rows, "NFUA Startup's own login check is not listed")
    pc_only = [i for i in ("xfce-session-target", "xfce-lock", "sys-geoclue", "sys-spice", "xfce-power-manager",
                           "xfce-clipman", "xfce-notifyd", "sys-xiccd", "nfua-scroll") if i in rows]
    check(pc_only == [] and st["hidden"] == [], "no row and no hidden row for this development PC's own items",
          (pc_only, st["hidden"]))
    check(user_autostart(sb) == {}, "reading wrote nothing into ~/.config/autostart")

    e = engine.Engine(readonly=True)
    it = {x["id"]: x for x in e.items}
    check(it["snipdaemon"]["script"] == "/usr/lib/nfua/nfua-snip/snip.py",
          "a ~/.local/bin command missing here: the package wrapper's script is what runs", it["snipdaemon"].get("script"))
    check(it["nfua-lockscreen"]["script"] == "/usr/lib/nfua/nfua-lockscreen/nfua-lockscreen",
          "the lock screen's packaged script", it["nfua-lockscreen"].get("script"))
    check(it["taskmgr"]["quit"] == ["/usr/bin/nfua-taskmgr", "--quit"] and it["taskmgr"]["script"] == "/usr/bin/nfua-taskmgr",
          "a compiled packaged command: quit and process match use /usr/bin", (it["taskmgr"].get("quit"), it["taskmgr"].get("script")))
    check(os.path.basename(it["nfua-edge-grab"]["file"]) == "nfua-edge-grab.desktop",
          "edge-grab: the package's file name nfua-edge-grab.desktop", it["nfua-edge-grab"]["file"])

    # the search daemon of the packaged unit is found (status), the unit is "static" (no [Install])
    p = subprocess.Popen([sys.executable, os.path.join(sb.projects, "nfua-search", "searchd.py")], env=sb.env(),
                         start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    try:
        import time
        time.sleep(0.3)
        rc, out, _ = cli(sb, "--status", "--json")
        sd = {r["id"]: r for r in json.loads(out)["items"]}.get("searchd", {})
        check(sd.get("running") and p.pid in sd.get("pids", []), "the packaged search daemon is found running", sd)
    finally:
        p.terminate()
        p.wait(5)

    # ---- what nfua-session-start reads: a fresh user never chose a start set
    rc, out, err = cli(sb, "--profile", "status", "--json")
    ps = json.loads(out) if rc == 0 else {}
    check(rc == 0 and ps.get("applied") is None and not ps.get("backups") and ps.get("current") == "full",
          "profile status of a fresh user: never chose (applied null, no backups, current full)", (ps, err[-300:]))
    low = [i for i in profiles.PROFILES["low-ram"]["off"]]
    names = {i: os.path.basename(it[i]["file"]) for i in low}

    rc, out, err = cli(sb, "--profile", "apply", "low-ram")
    check(rc == 3 and user_autostart(sb) == {}, "apply low-ram without --yes asks first (exit 3), nothing written",
          (rc, err[-300:], user_autostart(sb)))
    before_eff = effective(sb)
    rc, out, err = cli(sb, "--profile", "apply", "low-ram", "--yes")
    check(rc == 0, "nfua-startup --profile apply low-ram --yes exits 0 (the session's sign-in step)", (out, err[-400:]))
    ua = user_autostart(sb)
    check(sorted(ua) == sorted(names.values()), "a copy in ~/.config/autostart for exactly the Low-RAM items", sorted(ua))
    sysauto = os.path.join(sb.sysroot, SESSION.lstrip("/"), "autostart")
    copies_ok = all(ua.get(n) == open(os.path.join(sysauto, n)).read() + "Hidden=true\n" for n in names.values())
    check(copies_ok, "each copy = the package's entry + Hidden=true", {n: ua.get(n) for n in list(names.values())[:2]})
    check(digest(sb.sysroot) == sysdig, "the packaged files are unchanged")
    eff = effective(sb)
    check(before_eff - eff == set(names.values()) and eff <= before_eff,
          "the sign-in set lacks exactly the Low-RAM entries", sorted(before_eff - eff))
    check({"nfua-taskbar.desktop", "nfua-desktop.desktop", "nfua-search-service.desktop", "snip-print-watch.desktop",
           "nfua-power.desktop", "nfua-lockscreen.desktop"} <= eff, "the taskbar, desktop, search service, Print "
          "watcher, power handler and lock screen still start")
    rc, out, _ = cli(sb, "--profile", "status", "--json")
    ps = json.loads(out)
    check(ps.get("applied") == "low-ram" and ps.get("current") == "low-ram" and ps.get("backups") == 1,
          "status: Low-RAM applied and in force (nfua-session-start records it)", ps)
    rc, out, _ = cli(sb, "--profile", "apply", "low-ram", "--yes")
    check(rc == 0 and "already in place" in out and sorted(user_autostart(sb)) == sorted(ua),
          "a second apply changes nothing", out)

    # ---- the login check: a copy removed behind its back comes back (the saved choice wins)
    os.unlink(os.path.join(sb.config, "autostart", names["nfua-osd"]))
    rc, out, err = cli(sb, "--check", "--no-wait", "--no-live")
    check(rc == 0 and "nfua-osd" in out and user_autostart(sb).get(names["nfua-osd"]) == ua[names["nfua-osd"]],
          "the login check writes the Hidden copy again", (out, err[-300:]))

    # ---- undo: the copies go, the folder is as before (a backup of each copy is kept)
    rc, out, err = cli(sb, "--profile", "undo", "--yes")
    check(rc == 0 and user_autostart(sb) == {}, "profile undo removes the copies again", (out, err[-300:], sorted(user_autostart(sb))))
    c = json.load(open(os.path.join(sb.app_config, "config.json")))
    check(c.get("choices") == {} and not c.get("profile_backups") and "profile" not in c,
          "undo: no saved choice, no backup, no applied profile left", {k: c.get(k) for k in ("choices", "profile", "profile_backups")})
    bk = os.path.join(sb.home, ".local", "share", "nfua", "startup", "backups")
    kept = [n for d, _x, ns in os.walk(bk) for n in ns]
    check(set(names.values()) <= set(kept), "a backup of every removed copy is kept", sorted(set(kept))[:8])
    check(effective(sb) == before_eff, "the sign-in set is the package's again")

    # ---- searchd: the entry, not the unit
    calls0 = len(sb.calls())
    rc, out, err = cli(sb, "--set", "searchd", "off")
    new_calls = sb.calls()[calls0:]
    check(rc == 0 and "Hidden=true" in user_autostart(sb).get("nfua-search-service.desktop", ""),
          "searchd off = a Hidden copy of nfua-search-service.desktop", (out, err[-300:]))
    check(not [c for c in new_calls if c[:2] == ["systemctl", "--user"] and ("disable" in c or "enable" in c)],
          "searchd off runs no systemctl enable / disable", new_calls)
    rc, out, _ = cli(sb, "--set", "searchd", "on")
    check(rc == 0 and "nfua-search-service.desktop" not in user_autostart(sb), "searchd on removes the copy")

    # ---- a user's own file for a packaged name: it is theirs, only its Hidden line changes
    own = "[Desktop Entry]\nType=Application\nName=My indicator\nExec=nfua-osd --daemon --verbose\n"
    path = os.path.join(sb.config, "autostart", "nfua-osd.desktop")
    open(path, "w").write(own)
    rc, _o, _e = cli(sb, "--set", "nfua-osd", "off")
    check(open(path).read() == own + "Hidden=true\n", "a user's own file: off adds Hidden=true to it")
    rc, _o, _e = cli(sb, "--set", "nfua-osd", "on")
    check(os.path.exists(path) and open(path).read() == own, "a user's own file: on gives it back byte for byte")
    os.unlink(path)

    # ---- an uncatalogued packaged entry, and an override with no command of its own
    rc, _o, _e = cli(sb, "--set", "other:nfua-welcome", "off")
    check("Hidden=true" in user_autostart(sb).get("nfua-welcome.desktop", ""), "Other (packaged): off writes the copy")
    rc, _o, _e = cli(sb, "--set", "other:nfua-welcome", "on")
    check("nfua-welcome.desktop" not in user_autostart(sb), "Other (packaged): on removes it")
    open(os.path.join(sb.config, "autostart", "nfua-clipboard.desktop"), "w").write("[Desktop Entry]\nHidden=true\n")
    rc, out, err = cli(sb, "--get", "clipboard")
    check(out.strip() == "off", "a bare Hidden=true override of a packaged entry reads as off", out)
    rc, _o, _e = cli(sb, "--set", "clipboard", "on")
    check("nfua-clipboard.desktop" not in user_autostart(sb), "on removes such an override (no command of its own)")
    check(digest(sb.sysroot) == sysdig, "the packaged files are still unchanged")

    # ---- this PC's layout of edge-grab: the user's own edge-grab.desktop, no packaged entry
    os.unlink(os.path.join(sysauto, "nfua-edge-grab.desktop"))
    open(os.path.join(sb.config, "autostart", "edge-grab.desktop"), "w").write(
        "[Desktop Entry]\nType=Application\nName=Edge grab\nExec=" + sb.home + "/.local/bin/edge-grab-start --start\n")
    e = engine.Engine(readonly=True)
    eg = e.item("nfua-edge-grab")
    check(os.path.basename(eg["file"]) == "edge-grab.desktop" and not eg.get("sys_file") and e.installed(eg),
          "edge-grab: a development PC's edge-grab.desktop is the item's file", eg["file"])
    os.unlink(os.path.join(sb.config, "autostart", "edge-grab.desktop"))


def t_this_pc():
    """This PC (read only, a throwaway copy of its autostart folder and NFUA Startup config, its session's
    XDG_CONFIG_DIRS): no item takes a packaged entry, so every switch keeps the user-file rule it had
    before the package layout (on = the user's file exists and is not hidden)."""
    import shutil
    import tempfile
    if os.path.isdir(os.path.join(SESSION, "autostart")):
        print("  (this computer has NFUA packages installed: the read-only check is skipped)")
        return
    home = tempfile.mkdtemp(prefix="nfua-startup-thispc-", dir=os.path.join(REAL_HOME, ".cache"))
    saved = dict(os.environ)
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
                   XDG_CACHE_HOME=os.path.join(home, ".cache"), XDG_CONFIG_DIRS="/etc/xdg/xdg-xfce:/etc/xdg",
                   XDG_CURRENT_DESKTOP="XFCE")
        e = engine.Engine(env=env, readonly=True)
        check([it["id"] for it in e.items if it.get("sys_file")] == [],
              "this PC: no item takes a packaged entry", [it["id"] for it in e.items if it.get("sys_file")])
        xdg = [it for it in e.items if it["kind"] == "xdg"]
        old_rule = all(bool(e.enabled_on_disk(it)) == (os.path.exists(it["file"]) and
                                                       not engine.is_hidden(engine.read(it["file"])))
                       for it in xdg)
        check(xdg and old_rule, f"this PC: every autostart item ({len(xdg)}) reads by the user-file rule as before")
        check(os.path.basename(e.item("nfua-edge-grab")["file"]) in ("edge-grab.desktop", "nfua-edge-grab.desktop"),
              "this PC: edge-grab's own autostart file", e.item("nfua-edge-grab")["file"])
        check(e.item("searchd")["kind"] == "user-unit", "this PC: searchd is still the user unit")
        check(all(c["argv"][0] == "systemctl" and c["argv"][2] == "show" for c in e.run.log),
              "this PC (read only): only `systemctl show` ran")
    finally:
        os.environ.clear()
        os.environ.update(saved)
        if os.path.basename(home).startswith("nfua-startup-thispc-"):
            shutil.rmtree(home, ignore_errors=True)


def main():
    real_as, real_own = digest(REAL_AUTOSTART), digest(REAL_OWN)
    print("== this PC (read only)")
    try:
        t_this_pc()
    except Exception:
        traceback.print_exc()
        check(False, "this PC check crashed")
    sb = DistroSandbox()
    print(f"== distro sandbox {sb.root}")
    try:
        sb.enter()
        t_distro(sb)
    except Exception:
        traceback.print_exc()
        check(False, "distro part crashed")
    finally:
        sb.leave()
        leaks = sb.cleanup()
    check(not leaks, f"nothing outlives the test {leaks[:3]}")
    check(digest(REAL_AUTOSTART) == real_as, "the real autostart folder is unchanged")
    check(digest(REAL_OWN) == real_own, "the real NFUA Startup settings are unchanged")
    print("distro: %d passed, %d failed" % (PASS[0], len(FAIL)))
    for f in FAIL:
        print("  FAILED:", f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
