#!/usr/bin/env python3
"""M5 Wave 2 Finale tests: N-03 packaged hotkeys, N-09 single polkit agent, N-10 applied+outdated
profile, N-11 ELF age vs C/C++ sources, N-15 packaged status/autostart/dpkg/git cols/edge-grab,
N-25 parallel cmd_status ordering, empty legacy-names.txt guard, and wire/lib None fallback."""
import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import licences  # noqa: E402
import nfua_shell as S  # noqa: E402
import snapshot  # noqa: E402
import units  # noqa: E402

fails = total = 0


def check(name, ok, detail=""):
    global fails, total
    total += 1
    if not ok:
        fails += 1
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else "  (%s)" % (detail,)))


def exe(path, text="#!/bin/sh\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


# 1. N-03 packaged_hotkeys_check
with tempfile.TemporaryDirectory(prefix="nfua-m5-hk-") as d:
    os.makedirs(os.path.join(d, "nfua-session"), exist_ok=True)
    with open(os.path.join(d, "nfua-session", "install.py"), "w") as f:
        f.write('NFUA_XFWM4_KEYS = (("<Super>d", "show_desktop_key"), ("<Super>Left", "tile_left_key"), '
                '("<Super>Right", "tile_right_key"), ("<Super>Up", "tile_up_key"), ("<Super>Down", "tile_down_key"))\n'
                'IGNORED_HOTKEY_NAMES = ("Menu",)\n')
    for app_id, klist in [
        ("explorer", [("<Super>e", "nfua-explorer")]),
        ("lockscreen", [("<Super>l", "loginctl lock-session")]),
        ("settings", [("<Super>p", "nfua-settings --project"), ("<Super>i", "nfua-settings")]),
        ("actioncenter", [("<Super>a", "nfua-actioncenter")]),
        ("search", [("<Super>s", "nfua-search")]),
        ("run", [("<Super>r", "nfua-run")]),
        ("clipboard", [("<Super>v", "nfua-clipboard")]),
        ("taskbar", [("<Super>x", "nfua-taskbar --winx")]),
        ("gamemode", [("<Super>g", "nfua-gamemode --toggle")]),
        ("cad", [("<Primary><Alt>Delete", "nfua-cad --show")]),
        ("taskmgr", [("<Primary><Shift>Escape", "nfua-taskmgr")]),
    ]:
        pt = os.path.join(d, "nfua-" + app_id, "packaging", "package.toml")
        os.makedirs(os.path.dirname(pt), exist_ok=True)
        with open(pt, "w") as f:
            for k, cmd in klist:
                f.write('[[hotkey]]\nkey = "%s"\ncommand = "%s"\n' % (k, cmd))
    apps = [{"id": i, "dir": "nfua-" + i, "hotkeys": (["<Super>r"] if i == "run" else [])}
            for i in ("explorer", "lockscreen", "settings", "actioncenter", "search",
                      "run", "clipboard", "taskbar", "gamemode", "cad", "taskmgr")]
    name, bad, detail = S.packaged_hotkeys_check(apps, root=d)
    check("N-03: complete packaged hotkeys pass without conflicts", bad == [] and name in S.DEV_ONLY_CHECKS, (bad, detail))
    with open(os.path.join(d, "nfua-lockscreen", "packaging", "package.toml"), "w") as f:
        f.write('[[hotkey]]\nkey = "<Control><Alt>Delete"\ncommand = "clash"\n')
    _, bad2, _ = S.packaged_hotkeys_check(apps, root=d)
    check("N-03: missing <Super>l and <Primary><Alt>Delete conflict both flagged",
          any("conflict" in b and "<Primary><Alt>Delete" in b for b in bad2)
          and any("<Super>l" in b for b in bad2), bad2)


# 2. N-09 polkit_agents_check
polkit_app = {"id": "polkit-agent", "dir": "nfua-polkit-agent", "kind": "resident",
              "procs": [{"script": os.path.join(HERE, "no-such"), "role": "main"}]}
saved_fp = S.find_procs
try:
    S.find_procs = lambda a, t: ([{"pid": 100, "role": "main"}], 0)
    t_ok = [{"pid": 100, "argv": ["/usr/bin/python3", "/x/nfua-polkit-agent/run.py", "--daemon"]}]
    _, bad_ok, det_ok = S.polkit_agents_check(t_ok, [polkit_app], live_check=lambda _p: True)
    check("N-09: single active polkit agent passes", bad_ok == [] and "1 active" in det_ok, (bad_ok, det_ok))
    t_dup = t_ok + [{"pid": 200, "argv": ["/usr/libexec/polkit-mate-authentication-agent-1"]}]
    _, bad_dup, _ = S.polkit_agents_check(t_dup, [polkit_app], live_check=lambda _p: True)
    check("N-09: duplicate MATE polkit agent flagged", len(bad_dup) == 1 and "2 active" in bad_dup[0], bad_dup)
    _, bad_test_copy, _ = S.polkit_agents_check(t_dup, [polkit_app], live_check=lambda p: p == 100)
    check("N-09: test copy with is_live=False ignored", bad_test_copy == [], bad_test_copy)
    S.find_procs = lambda a, t: ([], 0)
    _, bad_none, _ = S.polkit_agents_check([], [polkit_app], live_check=lambda _p: True)
    check("N-09: 0 active when required flagged", len(bad_none) == 1 and "none active" in bad_none[0], bad_none)
finally:
    S.find_procs = saved_fp


# 3. N-10 startup_profile applied + outdated
with tempfile.TemporaryDirectory(prefix="nfua-m5-prof-") as d:
    st_script = exe(os.path.join(d, "nfua-startup"), """#!/usr/bin/python3
import json, sys
if sys.argv[1:4] == ["--profile", "status", "--json"]:
    print(json.dumps({"current": "custom", "applied": "low-ram",
                      "outdated": {"profile": "low-ram", "items": ["snipwatch"]}}))
elif sys.argv[1:4] == ["--profile", "show", "low-ram"]:
    print(json.dumps({"title": "Low-RAM", "items": [
        {"id": "startmenu", "profile": False, "now": False},
        {"id": "snipwatch", "profile": False, "now": True},
    ]}))
""")
    prof = S.startup_profile(st_script)
    check("N-10: custom with applied+outdated resolves low-ram disabled items",
          prof is not None and prof["id"] == "low-ram" and prof["off"] == {"startmenu"}, prof)
    st_plain_custom = exe(os.path.join(d, "nfua-startup-custom"), """#!/usr/bin/python3
import json
print(json.dumps({"current": "custom", "applied": "custom", "outdated": None}))
""")
    prof2 = S.startup_profile(st_plain_custom)
    check("N-10: plain custom without outdated still turns nothing off",
          prof2 is not None and prof2["off"] == set(), prof2)


# 4. N-11 elf_age_check
with tempfile.TemporaryDirectory(prefix="nfua-m5-elf-") as d:
    repo = os.path.join(d, "nfua-demo")
    os.makedirs(repo)
    src = os.path.join(repo, "client.c")
    with open(src, "w") as f:
        f.write("int main(void){return 0;}\n")
    subprocess.run(["git", "-C", repo, "init", "-q"], check=True)
    subprocess.run(["git", "-C", repo, "add", "client.c"], check=True)
    elf = os.path.join(repo, "demo-bin")
    with open(elf, "wb") as f:
        f.write(b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 16)
    os.chmod(elf, 0o755)
    now = time.time()
    os.utime(elf, (now - 100, now - 100))
    os.utime(src, (now, now))
    saved_root = S.ROOT
    S.ROOT = d
    try:
        app_demo = {"id": "demo", "dir": "nfua-demo", "new_dir": "nfua-demo",
                    "procs": [{"script": "nfua-demo/demo-bin", "role": "main"}]}
        name, bad, _ = S.elf_age_check([app_demo], root=d)
        check("N-11: ELF older than tracked C source flagged",
              name in S.DEV_ONLY_CHECKS and len(bad) == 1 and "demo-bin" in bad[0], bad)
        os.utime(elf, (now + 10, now + 10))
        _, bad2, _ = S.elf_age_check([app_demo], root=d)
        check("N-11: rebuilt ELF newer than source passes", bad2 == [], bad2)
    finally:
        S.ROOT = saved_root


# 5. N-15 packaged data packages, switched_on_when system autostart, hidden git cols, catalog_has edge-grab
with tempfile.TemporaryDirectory(prefix="nfua-m5-pkg-") as d:
    auto = os.path.join(d, "xdg-nfua", "autostart")
    os.makedirs(auto)
    with open(os.path.join(auto, "nfua-keys.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nExec=/usr/bin/nfua-keys\n")
    saved = (S.HOME, S.AUTOSTART, S.ROOT, S.PACKAGED_ROOT, S.SYSTEM_BIN,
             os.environ.get("NFUA_SHELL_NFUA_AUTOSTART"), os.environ.get("NFUA_SHELL_DPKG_INSTALLED"))
    S.HOME, S.AUTOSTART, S.ROOT = d, os.path.join(d, "home-auto"), os.path.join(d, "no-dev")
    S.PACKAGED_ROOT, S.SYSTEM_BIN = os.path.join(d, "usr-lib"), (os.path.join(d, "usr-bin"),)
    os.environ["NFUA_SHELL_NFUA_AUTOSTART"] = auto
    os.environ["NFUA_SHELL_DPKG_INSTALLED"] = "nfua-session nfua-cursors nfua-backgrounds nfua-boot-splash linux-gamecapture"
    try:
        k_app = {"id": "keys", "kind": "resident", "switched_on_when": "~/.config/autostart/nfua-keys.desktop"}
        check("N-15: switched_on_when finds /etc/xdg/xdg-nfua/autostart/nfua-keys.desktop",
              S.effective_kind(k_app) == "resident", S.effective_kind(k_app))
        bg = {"id": "backgrounds", "name": "B", "dir": "nfua-backgrounds", "new_dir": "nfua-backgrounds",
              "kind": "data", "path": os.path.join(d, "no-dev", "nfua-backgrounds"),
              "autostart": [], "procs": []}
        check("N-15: dpkg data package detected by app_installed and app_status",
              S.app_installed(bg) and S.app_status(bg, [], installed=True)["state"] == "installed",
              S.app_status(bg, [], installed=True))
        saved_pk = S.PACKAGED_AUTOSTART.get("edge-grab.desktop")
        S.PACKAGED_AUTOSTART["edge-grab.desktop"] = "nfua-edge-grab.desktop"
        try:
            check("N-15: catalog_has resolves edge-grab.desktop <-> nfua-edge-grab.desktop even with empty legacy table",
                  S.catalog_has("edge-grab.desktop", {"nfua-edge-grab.desktop"}, table={}))
        finally:
            if saved_pk is None:
                S.PACKAGED_AUTOSTART.pop("edge-grab.desktop", None)
            else:
                S.PACKAGED_AUTOSTART["edge-grab.desktop"] = saved_pk
        # cmd_status omits LAST COMMIT and REPO in packaged/installed mode
        args = S.Args()
        args.names, args.json, args.installed = ["backgrounds"], False, True
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = S.cmd_status([bg], args)
        out_txt = buf.getvalue()
        check("N-15: cmd_status --installed omits git columns",
              rc == 0 and "LAST COMMIT" not in out_txt and "REPO" not in out_txt and "installed" in out_txt, out_txt)
    finally:
        S.HOME, S.AUTOSTART, S.ROOT, S.PACKAGED_ROOT, S.SYSTEM_BIN, old_na, old_dp = saved
        for k, v in (("NFUA_SHELL_NFUA_AUTOSTART", old_na), ("NFUA_SHELL_DPKG_INSTALLED", old_dp)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# 6. N-25 parallel cmd_status preserves deterministic order
with tempfile.TemporaryDirectory(prefix="nfua-m5-par-") as d:
    delays = [("z-slow", 0.25), ("a-med", 0.10), ("m-fast", 0.01)]
    par_apps = []
    for aid, sec in delays:
        sc = exe(os.path.join(d, aid + ".sh"),
                 "#!/bin/sh\nsleep %s\necho '{\"running\": false}'\n" % sec)
        par_apps.append({"id": aid, "name": aid, "dir": "nfua-" + aid, "new_dir": "nfua-" + aid,
                         "kind": "ondemand", "path": d, "autostart": [], "procs": [], "status": [sc], "status_kind": "json"})
    args = S.Args()
    args.names, args.json, args.installed = [], True, False
    buf = io.StringIO()
    t0 = time.monotonic()
    with contextlib.redirect_stdout(buf):
        rc = S.cmd_status(par_apps, args)
    dt = time.monotonic() - t0
    rows = json.loads(buf.getvalue())
    check("N-25: parallel cmd_status preserves app order and runs faster than serial",
          rc == 0 and [r["id"] for r in rows] == ["z-slow", "a-med", "m-fast"] and dt < 0.35,
          ([r["id"] for r in rows], round(dt, 3)))


# 7. Empty-legacy & wire/lib None fallback guards + licences.ART_DIRS
check("licences.ART_DIRS includes avatars", "avatars" in licences.ART_DIRS, licences.ART_DIRS)
check("empty legacy-names.txt returns {} safely", snapshot._read_legacy("folder", os.path.join(HERE, "no-such-legacy.txt")) == {})
saved_lib_env = os.environ.get("NFUA_COMMON")
os.environ["NFUA_COMMON"] = "/nonexistent-nfua-common"
try:
    check("_has_lib returns False cleanly for absent path", not S._has_lib("/nonexistent-nfua-common"))
    check("units._lib_data returns None cleanly for nonexistent file", units._lib_data("no-such-file.json") is None)
finally:
    if saved_lib_env is None:
        os.environ.pop("NFUA_COMMON", None)
    else:
        os.environ["NFUA_COMMON"] = saved_lib_env


# 8. Live USB lockscreen & dormant unpaired phonelink in is_live_usb / app_status / resident_findings
with tempfile.TemporaryDirectory(prefix="nfua-m5-live-") as d:
    cmd_live = os.path.join(d, "cmdline-live")
    cmd_norm = os.path.join(d, "cmdline-norm")
    casper = os.path.join(d, "casper")
    os.makedirs(casper)
    with open(cmd_live, "w") as f:
        f.write("BOOT_IMAGE=/casper/vmlinuz boot=casper quiet splash\n")
    with open(cmd_norm, "w") as f:
        f.write("BOOT_IMAGE=/vmlinuz root=UUID=1234 quiet splash\n")
    check("is_live_usb detects boot=casper in cmdline",
          S.is_live_usb(cmdline_path=cmd_live, casper_dir=os.path.join(d, "nope")))
    check("is_live_usb detects existing casper_dir",
          S.is_live_usb(cmdline_path=os.path.join(d, "nope"), casper_dir=casper))
    check("is_live_usb returns False on normal installed boot",
          not S.is_live_usb(cmdline_path=cmd_norm, casper_dir=os.path.join(d, "nope")))

    pl_script = exe(os.path.join(d, "pl-status.py"),
                    "#!/usr/bin/env python3\nimport json, sys\nprint(json.dumps({'devices': []}))\n")
    pl_app = {"id": "phonelink", "name": "Phone Link", "dir": "nfua-phonelink", "kind": "resident",
              "path": d, "autostart": [], "procs": [], "status": [pl_script], "status_kind": "json"}
    ls_app = {"id": "lockscreen", "name": "Lock screen", "dir": "nfua-lockscreen", "kind": "resident",
              "path": d, "autostart": [], "procs": []}
    pl_row = S.app_status(pl_app, [])
    check("app_status captures own_status_data and reports stopped for dormant phonelink",
          pl_row["state"] == "stopped" and isinstance(pl_row.get("own_status_data"), dict)
          and pl_row["own_status_data"].get("devices") == [], pl_row)

    ls_row = {"id": "lockscreen", "state": "stopped", "missing_parts": [], "own_status_detail": "not running"}
    bad_live, off_live = S.resident_findings([ls_app, pl_app], [ls_row, pl_row], prof=None, live_usb=True)
    check("Live USB lockscreen + unpaired phonelink are expected off, not problems",
          bad_live == [] and off_live == ["lockscreen (live USB)", "phonelink (no paired phone)"],
          (bad_live, off_live))

    bad_norm, off_norm = S.resident_findings([ls_app, pl_app], [ls_row, pl_row], prof=None, live_usb=False)
    check("Non-Live USB stopped lockscreen is still flagged while unpaired phonelink is dormant",
          bad_norm == ["lockscreen: stopped"] and off_norm == ["phonelink (no paired phone)"],
          (bad_norm, off_norm))

    pl_paired = dict(pl_row, own_status_data={"devices": [{"id": "phone-1", "name": "Phone"}]})
    bad_paired, off_paired = S.resident_findings([pl_app], [pl_paired], prof=None, live_usb=False)
    check("Stopped phonelink WITH paired device is still reported as a problem",
          bad_paired == ["phonelink: stopped"] and off_paired == [], (bad_paired, off_paired))

    pl_nojson = dict(pl_row, own_status_data=None)
    bad_nojson, off_nojson = S.resident_findings([pl_app], [pl_nojson], prof=None, live_usb=False)
    check("Stopped phonelink without status JSON is still reported as a problem",
          bad_nojson == ["phonelink: stopped"] and off_nojson == [], (bad_nojson, off_nojson))

    for bad_data_label, bad_data in (("empty dict", {}), ("devices=None", {"devices": None}), ("running=false only", {"running": False})):
        pl_bad = dict(pl_row, own_status_data=bad_data)
        b_res, o_res = S.resident_findings([pl_app], [pl_bad], prof=None, live_usb=False)
        check("Stopped phonelink with %s is still reported as a problem" % bad_data_label,
              b_res == ["phonelink: stopped"] and o_res == [], (b_res, o_res))

print("%d passed, %d failed" % (total - fails, fails))
sys.exit(1 if fails else 0)
