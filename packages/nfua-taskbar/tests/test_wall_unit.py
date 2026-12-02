#!/usr/bin/env python3
"""Unit tests for Taskbar Wall (R25, wall.py). No display, no GTK, uses fake /proc trees and
disposable child processes (never touches host processes).

Last line: "N checks, M failed"."""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import wall  # noqa: E402

count = fails = 0


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)), flush=True)


def make_proc(root, pid, *, comm, state="S", ppid=1, pgrp=None, sid=100, starttime=12345,
              cmdline=None, environ=None, exe=None):
    d = os.path.join(root, str(pid))
    os.makedirs(d, exist_ok=True)
    pgrp = pid if pgrp is None else pgrp
    # /proc/<pid>/stat: pid (comm) state ppid pgrp sid tty tpgid flags minflt cminflt majflt cmajflt utime stime cutime cstime priority nice threads itrealvalue starttime
    # fields after ')': index 0=state, 1=ppid, 2=pgrp, 3=sid, ..., 19=starttime
    after = [state, str(ppid), str(pgrp), str(sid)] + ["0"] * 15 + [str(starttime), "0", "0"]
    with open(os.path.join(d, "stat"), "wb") as f:
        f.write(("%d (%s) %s\n" % (pid, comm, " ".join(after))).encode("utf-8"))
    with open(os.path.join(d, "comm"), "wb") as f:
        f.write((comm + "\n").encode("utf-8"))
    with open(os.path.join(d, "cmdline"), "wb") as f:
        if cmdline:
            f.write(b"\0".join(str(a).encode("utf-8") for a in cmdline) + b"\0")
    with open(os.path.join(d, "environ"), "wb") as f:
        if environ:
            f.write(b"\0".join(("%s=%s" % (k, v)).encode("utf-8") for k, v in environ.items()) + b"\0")
    if exe:
        link = os.path.join(d, "exe")
        if os.path.lexists(link):
            os.remove(link)
        os.symlink(exe, link)


def make_entry(pid, proc_root, *, wm_class=("", ""), desktop_hint="", app_id="", title="App", name="App"):
    st = wall.read_stat(pid, proc_root)
    cmd = wall.read_cmdline(pid, proc_root)
    exe = wall.read_exe(pid, proc_root)
    env = wall.read_environ(pid, proc_root)
    gi = wall.classify_game(pid, wm_class=wm_class, cmdline=cmd, environ=env, exe=exe, proc_root=proc_root)
    return wall.WallEntry(
        xid=0x100000 + pid,
        pid=pid,
        starttime=st["starttime"] if st else None,
        comm=st["comm"] if st else "",
        exe=exe,
        cmdline=cmd,
        wm_class=wm_class,
        title=title,
        name=name,
        group_key="class:%s" % (wm_class[1] or (st["comm"] if st else pid)),
        app_id=app_id,
        desktop_hint=desktop_hint,
        is_game=gi["is_game"],
        game_reason=gi["reason"],
        steam_app_id=gi["steam_app_id"],
        reaper_pid=gi["reaper_pid"],
        reaper_starttime=gi["reaper_starttime"],
    )


tmp = tempfile.mkdtemp(prefix="nfua-wall-unit-")
try:
    proc = os.path.join(tmp, "proc")
    os.makedirs(proc)

    # ---- 1. /proc stat parsing (including parens/spaces in comm, zombie state, recycled starttime)
    make_proc(proc, 1000, comm="My (Weird) Game", state="S", ppid=1, starttime=998877)
    st = wall.read_stat(1000, proc)
    check("read_stat handles spaces and parens in comm",
          st is not None and st["comm"] == "My (Weird) Game" and st["starttime"] == 998877, st)
    check("is_pid_alive matches exact starttime", wall.is_pid_alive(1000, 998877, proc))
    check("is_pid_alive rejects mismatched starttime (recycled PID)", not wall.is_pid_alive(1000, 111111, proc))

    make_proc(proc, 1001, comm="exited-app", state="Z", ppid=1, starttime=555)
    check("is_pid_alive treats zombie (Z) as exited", not wall.is_pid_alive(1001, 555, proc))

    # ---- 2. Game detection: STEAM_GAME, steam_app_*, reaper AppId=..., Wine/Proton/.exe, gamescope, nfua-games
    make_proc(proc, 2000, comm="reaper", ppid=1, starttime=20001,
              cmdline=["/usr/share/steam/reaper", "SteamLaunch", "AppId=1091500", "--", "proton", "waitforexitandrun"])
    make_proc(proc, 2001, comm="wine64-preload", ppid=2000, starttime=20002,
              cmdline=["/opt/proton/files/bin/wine64-preloader", "Z:\\games\\CyberGame.exe"],
              environ={"STEAM_GAME": "1091500", "PROTON_VERB": "waitforexitandrun"})
    g_proton = wall.classify_game(2001, wm_class=("steam_app_1091500", "steam_app_1091500"), proc_root=proc)
    check("Proton game with reaper AppId + STEAM_GAME + .exe detected as game with reaper tracked",
          g_proton["is_game"] and g_proton["steam_app_id"] == "1091500"
          and g_proton["reaper_pid"] == 2000 and g_proton["reaper_starttime"] == 20001, g_proton)

    # Game entry stays alive if reaper stays alive even after child window PID exits!
    e_proton = make_entry(2001, proc, wm_class=("steam_app_1091500", "steam_app_1091500"), name="CyberGame")
    shutil.rmtree(os.path.join(proc, "2001"))
    check("Game entry stays alive while Steam reaper is still running", e_proton.is_alive(proc))
    shutil.rmtree(os.path.join(proc, "2000"))
    check("Game entry exits once both PID and Steam reaper have exited", not e_proton.is_alive(proc))

    # Gamescope
    make_proc(proc, 2010, comm="gamescope", ppid=1, starttime=20101, cmdline=["gamescope", "-f", "--", "./game"])
    make_proc(proc, 2011, comm="mygame", ppid=2010, starttime=20102, cmdline=["./mygame"])
    g_gs = wall.classify_game(2011, wm_class=("gamescope", "gamescope"), proc_root=proc)
    check("gamescope game detected as game", g_gs["is_game"], g_gs)

    # Wine / .exe without Steam
    make_proc(proc, 2020, comm="game.exe", ppid=1, starttime=20201,
              cmdline=["/usr/bin/wine", "C:\\Program Files\\Game\\Arena.exe"],
              environ={"WINEPREFIX": "/tmp/pfx"})
    g_wine = wall.classify_game(2020, wm_class=("arena.exe", "arena.exe"), proc_root=proc)
    check("standalone Wine .exe detected as game", g_wine["is_game"], g_wine)

    # nfua-games launch vs nfua-games itself
    make_proc(proc, 2030, comm="python3", ppid=1, starttime=20301,
              cmdline=["/usr/bin/python3", "/usr/lib/nfua/nfua-games/run.py", "--steam-watch"])
    make_proc(proc, 2031, comm="native-game", ppid=2030, starttime=20302,
              cmdline=["/usr/games/native-game"])
    g_ng_child = wall.classify_game(2031, wm_class=("native-game", "NativeGame"), proc_root=proc)
    check("game launched by nfua-games is detected as game", g_ng_child["is_game"] and g_ng_child["reason"] == "nfua-games", g_ng_child)
    g_ng_self = wall.classify_game(2030, wm_class=("nfua-games", "nfua-games"), proc_root=proc)
    check("nfua-games itself is NOT misclassified as a game", not g_ng_self["is_game"], g_ng_self)

    # Steam client itself (NO STEAM_GAME / reaper) is NOT misclassified as a game
    make_proc(proc, 2040, comm="steam", ppid=1, starttime=20401, cmdline=["/usr/bin/steam"], exe="/usr/bin/steam")
    make_proc(proc, 2041, comm="steamwebhelper", ppid=2040, starttime=20402, cmdline=["/usr/lib/steam/steamwebhelper"])
    g_steam = wall.classify_game(2041, wm_class=("steamwebhelper", "steam"), proc_root=proc)
    check("Steam client itself is NOT misclassified as a game", not g_steam["is_game"], g_steam)

    # ---- 3. Resident NFUA shell daemons / --background helpers skipped; normal apps kept
    resident_cases = [
        (3001, "python3", ["/usr/bin/python3", "/usr/lib/nfua/nfua-explorer/run.py", "--background"], ("nfua-explorer", "nfua-explorer")),
        (3002, "python3", ["/usr/bin/python3", "/usr/lib/nfua/nfua-photoviewer/run.py", "--background"], ("nfua-photoviewer", "nfua-photoviewer")),
        (3003, "nfua-taskmgr", ["/usr/bin/nfua-taskmgr", "--hidden"], ("nfua-taskmgr", "nfua-taskmgr")),
        (3004, "python3", ["/usr/bin/python3", "/usr/lib/nfua/nfua-settings/run.py", "--project", "--resident"], ("nfua-settings", "nfua-settings")),
        (3005, "python3", ["/usr/bin/python3", "/usr/lib/nfua/nfua-games/run.py", "--steam-watch"], ("nfua-games", "nfua-games")),
        (3006, "python3", ["/usr/bin/python3", "/usr/lib/nfua/nfua-actioncenter/run.py", "--daemon"], ("nfua-actioncenter", "nfua-actioncenter")),
        (3007, "python3", ["/usr/bin/python3", "/usr/lib/nfua/nfua-startmenu/nfua-startmenu.py", "--daemon"], ("nfua-startmenu", "nfua-startmenu")),
    ]
    all_res_skipped = True
    for rpid, rcomm, rcmd, rwc in resident_cases:
        make_proc(proc, rpid, comm=rcomm, ppid=1, starttime=rpid * 10, cmdline=rcmd)
        ent = make_entry(rpid, proc, wm_class=rwc, name=rwc[0])
        keep, reason = wall.should_pin_entry(ent, tray_owners=[], proc_root=proc)
        if keep or reason != "resident-shell":
            all_res_skipped = False
            check("resident daemon %s skipped" % rwc[0], False, (keep, reason))
    check("all 7 known resident NFUA shell daemons / --background helpers are skipped", all_res_skipped)

    # Non-tray GUI app (e.g. a normal editor or calculator) -> KEPT pinned
    make_proc(proc, 3100, comm="myeditor", ppid=1, starttime=31001, cmdline=["/usr/bin/myeditor", "/opt/nfua-settings/notes.txt"], exe="/usr/bin/myeditor")
    e_gui = make_entry(3100, proc, wm_class=("myeditor", "MyEditor"), name="MyEditor")
    keep_gui, reason_gui = wall.should_pin_entry(e_gui, tray_owners=[], proc_root=proc)
    check("non-tray GUI app (even opening a path containing nfua-settings) stays pinned on Taskbar Wall",
          keep_gui and reason_gui == "non-tray-gui", (keep_gui, reason_gui))

    # ---- 4. Tray ownership skipping (SNI PID, multi-process ancestor, WM_CLASS/id, XEmbed)
    # Steam client owns tray icon by ancestor PID (2040)
    e_steam = make_entry(2041, proc, wm_class=("steamwebhelper", "steam"), name="Steam")
    keep_st, reason_st = wall.should_pin_entry(
        e_steam,
        tray_owners=[{"kind": "sni", "id": "steam", "title": "Steam", "pid": 2040, "wm_class": (), "icon_name": "steam"}],
        proc_root=proc,
    )
    check("Steam client owning live SNI tray icon is skipped", not keep_st and reason_st == "tray-owner", (keep_st, reason_st))

    # OBS / qBittorrent / Discord / Telegram tray icons
    make_proc(proc, 3200, comm="obs", ppid=1, starttime=32001, cmdline=["/usr/bin/obs"], exe="/usr/bin/obs")
    e_obs = make_entry(3200, proc, wm_class=("obs", "obs"), app_id="com.obsproject.Studio", name="OBS Studio")
    keep_obs, reason_obs = wall.should_pin_entry(
        e_obs,
        tray_owners=[{"kind": "sni", "id": "obs", "title": "OBS", "pid": 3200, "wm_class": (), "icon_name": "com.obsproject.Studio"}],
        proc_root=proc,
    )
    check("OBS owning live SNI tray icon is skipped", not keep_obs and reason_obs == "tray-owner", (keep_obs, reason_obs))

    # XEmbed tray icon match by PID
    make_proc(proc, 3210, comm="qbittorrent", ppid=1, starttime=32101, cmdline=["/usr/bin/qbittorrent"], exe="/usr/bin/qbittorrent")
    e_qb = make_entry(3210, proc, wm_class=("qbittorrent", "qBittorrent"), name="qBittorrent")
    keep_qb, reason_qb = wall.should_pin_entry(
        e_qb,
        tray_owners=[{"kind": "xembed", "id": "qbittorrent", "title": "qBittorrent", "pid": 3210, "wm_class": ("qbittorrent", "qBittorrent"), "icon_name": ""}],
        proc_root=proc,
    )
    check("qBittorrent owning live XEmbed tray icon is skipped", not keep_qb and reason_qb == "tray-owner", (keep_qb, reason_qb))

    # Game is STILL kept pinned even if a tray icon exists (e.g., Steam tray or Wine stub icon)!
    e_game_tray = make_entry(2020, proc, wm_class=("arena.exe", "arena.exe"), name="Arena")
    keep_gt, reason_gt = wall.should_pin_entry(
        e_game_tray,
        tray_owners=[{"kind": "xembed", "id": "arena.exe", "title": "Arena", "pid": 2020, "wm_class": ("arena.exe",), "icon_name": ""}],
        proc_root=proc,
    )
    check("Wine/Proton game stays pinned even if it has a stub XEmbed tray icon", keep_gt and reason_gt.startswith("game:"), (keep_gt, reason_gt))

    # ---- 5. Protected processes & PID starttime verification for Force close
    make_proc(proc, 4000, comm="xfwm4", ppid=1, starttime=40001, cmdline=["xfwm4"])
    check("protected session process (xfwm4) is refused by is_protected_pid",
          wall.is_protected_pid(4000, my_pid=9999, my_uid=os.getuid(), proc_root=proc))
    e_prot = make_entry(4000, proc, wm_class=("xfwm4", "Xfwm4"), name="xfwm4")
    check("collect_kill_targets returns [] for protected process",
          wall.collect_kill_targets(e_prot, proc_root=proc, my_pid=9999, my_uid=os.getuid()) == [])

    # Real disposable child process: verify exact starttime matching & recycled PID rejection
    child = subprocess.Popen(["sleep", "60"])
    try:
        real_st = wall.read_stat(child.pid)
        check("real disposable child has valid starttime", real_st is not None and real_st["starttime"] > 0, real_st)
        e_child_ok = wall.WallEntry(xid=0x9001, pid=child.pid, starttime=real_st["starttime"], comm="sleep", name="sleep")
        t_ok = wall.collect_kill_targets(e_child_ok)
        check("collect_kill_targets includes verified child PID + starttime",
              t_ok == [(child.pid, real_st["starttime"])], t_ok)
        e_child_stale = wall.WallEntry(xid=0x9001, pid=child.pid, starttime=real_st["starttime"] + 999, comm="sleep", name="sleep")
        t_stale = wall.collect_kill_targets(e_child_stale)
        check("collect_kill_targets rejects mismatched starttime (recycled PID never killed)",
              t_stale == [], t_stale)
    finally:
        child.terminate()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=3)

    # Self and own ancestors are always protected
    check("own PID is always protected", wall.is_protected_pid(os.getpid()))
    ancs = wall.taskbar_ancestors()
    check("parent PID is protected via taskbar_ancestors", os.getppid() in ancs and wall.is_protected_pid(os.getppid()))

    # ---- 6. Review P1 regressions: Python-hosted critical NFUA daemons, 15-char comm, unreadable UID, None starttime
    for ppid_i, pname, pcmd in (
        (4101, "nfua-power", ["/usr/bin/python3", "/usr/lib/nfua/nfua-power/run.py", "--daemon"]),
        (4102, "nfua-lockscreen", ["/usr/bin/python3", "/usr/lib/nfua/nfua-lockscreen/nfua-lockscreen", "--daemon"]),
        (4103, "nfua-polkit-agent", ["/usr/bin/python3", "/usr/lib/nfua/nfua-polkit-agent/run.py", "--daemon"]),
    ):
        make_proc(proc, ppid_i, comm="python3", ppid=1, starttime=ppid_i * 10, cmdline=pcmd, exe="/usr/bin/python3")
        check("Python-hosted critical daemon %s (comm=python3) is protected" % pname,
              wall.is_protected_pid(ppid_i, my_pid=9999, my_uid=os.getuid(), proc_root=proc))
        ent_p = make_entry(ppid_i, proc, wm_class=(pname, pname), name=pname)
        check("collect_kill_targets returns [] for Python-hosted %s" % pname,
              wall.collect_kill_targets(ent_p, proc_root=proc, my_pid=9999, my_uid=os.getuid()) == [])

    # 15-char kernel-truncated comm names
    make_proc(proc, 4110, comm="gnome-keyring-d", ppid=1, starttime=41100, cmdline=["/usr/bin/gnome-keyring-daemon"])
    check("15-char truncated gnome-keyring-d is protected",
          wall.is_protected_pid(4110, my_pid=9999, my_uid=os.getuid(), proc_root=proc))
    make_proc(proc, 4111, comm="nfua-polkit-age", ppid=1, starttime=41110, cmdline=["nfua-polkit-agent"])
    check("15-char truncated nfua-polkit-age is protected",
          wall.is_protected_pid(4111, my_pid=9999, my_uid=os.getuid(), proc_root=proc))

    # Unreadable UID fails closed (returns True)
    make_proc(proc, 4120, comm="normalapp", ppid=1, starttime=41200, cmdline=["/usr/bin/normalapp"])
    orig_read_uid = wall.read_uid
    try:
        wall.read_uid = lambda _pid, _root="/proc": None
        check("unreadable UID (uid is None) fails closed in is_protected_pid",
              wall.is_protected_pid(4120, my_pid=9999, my_uid=os.getuid(), proc_root=proc))
    finally:
        wall.read_uid = orig_read_uid

    # starttime is None must NEVER produce kill targets
    e_none_st = wall.WallEntry(xid=0x9002, pid=4120, starttime=None, comm="normalapp", name="normalapp")
    check("collect_kill_targets rejects entry with starttime=None",
          wall.collect_kill_targets(e_none_st, proc_root=proc, my_pid=9999, my_uid=os.getuid()) == [])
    e_none_reaper = wall.WallEntry(xid=0x9003, pid=0, starttime=None, reaper_pid=4120, reaper_starttime=None,
                                   comm="normalapp", name="normalapp")
    check("collect_kill_targets rejects entry with reaper_starttime=None",
          wall.collect_kill_targets(e_none_reaper, proc_root=proc, my_pid=9999, my_uid=os.getuid()) == [])

    # ---- 7. Review P1 regression: session-wide tuning env vars must NOT misclassify non-games as games
    sess_tuning = {
        "PROTON_ENABLE_NVAPI": "1",
        "PROTON_LOG": "1",
        "WINEFSYNC": "1",
        "WINEESYNC": "1",
        "WINEPREFIX": "/tmp/user-default-wine",
    }
    make_proc(proc, 4200, comm="steam", ppid=1, starttime=42000, cmdline=["/usr/bin/steam"],
              exe="/usr/bin/steam", environ=sess_tuning)
    g_st_env = wall.classify_game(4200, wm_class=("steam", "steam"), proc_root=proc, session_environ=sess_tuning)
    check("Steam client with session PROTON_ENABLE_NVAPI/WINEFSYNC/inherited WINEPREFIX is NOT a game",
          not g_st_env["is_game"], g_st_env)

    make_proc(proc, 4201, comm="obs", ppid=1, starttime=42010, cmdline=["/usr/bin/obs"],
              exe="/usr/bin/obs", environ=sess_tuning)
    g_obs_env = wall.classify_game(4201, wm_class=("obs", "obs"), proc_root=proc, session_environ=sess_tuning)
    check("tray app (OBS) with session tuning env vars is NOT a game", not g_obs_env["is_game"], g_obs_env)

    make_proc(proc, 4202, comm="python3", ppid=1, starttime=42020,
              cmdline=["/usr/bin/python3", "/usr/lib/nfua/nfua-explorer/run.py", "--background"],
              exe="/usr/bin/python3", environ=sess_tuning)
    g_res_env = wall.classify_game(4202, wm_class=("nfua-explorer", "nfua-explorer"), proc_root=proc,
                                   session_environ=sess_tuning)
    check("resident NFUA daemon with session tuning env vars is NOT a game", not g_res_env["is_game"], g_res_env)
    # Even if an entry had is_game=True forced, resident shell daemon check wins in should_pin_entry
    e_res_forced = make_entry(4202, proc, wm_class=("nfua-explorer", "nfua-explorer"), name="NFUA Explorer")
    e_res_forced.is_game = True
    keep_rf, reason_rf = wall.should_pin_entry(e_res_forced, tray_owners=[], proc_root=proc)
    check("should_pin_entry skips resident NFUA daemon even before is_game",
          not keep_rf and reason_rf == "resident-shell", (keep_rf, reason_rf))

    # ---- 8. Review P1/P2 regressions: adopt() respects tasks.wall=False, bring_to_front skips unwanted windows
    class _FakeStrip:
        def __init__(self, wall_on):
            self.cfg = {"wall": wall_on}
            self.by_xid = {}
            self.pinned = []
            self.activated = []
            self.x = None
            self.screen = None

        def wall_pin(self, entry):
            self.pinned.append(entry)

        def _wanted(self, w):
            return not getattr(w, "skip", False)

        def activate_window(self, w, ts, toggle=True):
            self.activated.append(w)

    fstrip = _FakeStrip(wall_on=False)
    tw = wall.TaskbarWall(fstrip)
    child2 = subprocess.Popen(["sleep", "30"])
    try:
        st2 = wall.read_stat(child2.pid)
        e_adopt = wall.WallEntry(xid=0x9010, pid=child2.pid, starttime=st2["starttime"],
                                 comm="sleep", name="sleep", group_key="win:sleep")
        tw.adopt([e_adopt])
        check("TaskbarWall.adopt() skips restoring entries and does not start poll when tasks.wall=False",
              tw.active == {} and fstrip.pinned == [] and tw._poll_timer == 0,
              (tw.active, fstrip.pinned, tw._poll_timer))
    finally:
        child2.terminate()
        try:
            child2.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child2.kill()
            child2.wait(timeout=3)

    # bring_to_front skips SKIP_TASKLIST / unwanted sibling windows and falls back to map_and_activate(entry.xid)
    class _FakeWin:
        def __init__(self, xid, pid, skip):
            self._xid, self._pid, self.skip = xid, pid, skip
        def get_xid(self): return self._xid
        def get_pid(self): return self._pid
        def get_class_instance_name(self): return "app"
        def get_class_group_name(self): return "App"

    class _FakeScreen:
        def __init__(self, wins): self._wins = wins
        def get_windows(self): return list(self._wins)

    class _FakeX:
        def __init__(self): self.mapped = []
        def window_exists(self, xid): return xid == 0x7777
        def map_and_activate(self, xid, ts=0): self.mapped.append(xid); return True

    fstrip2 = _FakeStrip(wall_on=True)
    fstrip2.screen = _FakeScreen([_FakeWin(0x8888, 5555, skip=True)])
    fstrip2.x = _FakeX()
    tw2 = wall.TaskbarWall(fstrip2)
    e_btf = wall.WallEntry(xid=0x7777, pid=5555, starttime=123, comm="app", name="App", group_key="win:app")
    ok_btf = tw2.bring_to_front(e_btf, 0)
    check("bring_to_front skips SKIP_TASKLIST helper window and calls map_and_activate(entry.xid)",
          ok_btf and fstrip2.activated == [] and fstrip2.x.mapped == [0x7777]
          and tw2.last_action.get("method") == "xmap",
          (ok_btf, fstrip2.activated, fstrip2.x.mapped, tw2.last_action))

finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
