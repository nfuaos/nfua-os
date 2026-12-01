"""Stand-in libraries for the tests (standard library only): a Steam folder with three games,
two tools, a second library, a library on a drive that is not connected, two accounts, a
non-Steam shortcut and pictures; a Games folder; menu entries; and stand-in commands for steam,
Game Mode, Performance Presets and the overlay (they only log what they were asked).

    paths = fixtures.build(W)      # everything under W; returns names -> paths
    fixtures.env(paths)            # the variables that point the Game Library at it
"""
import json
import os
import stat
import struct
import sys
import time
import zlib

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from nfua_games import vdf  # noqa: E402

SECRET = "TOPSECRET-TOKEN-4711"          # must never show up in any output
NOW = int(time.time())


def png(path, w, h, seed):
    """A small picture: a two-colour gradient with diagonal stripes (neutral stand-in art)."""
    import hashlib
    hb = hashlib.sha256(seed.encode()).digest()
    c1, c2 = hb[0:3], hb[3:6]
    rows = []
    for y in range(h):
        t = y / max(1, h - 1)
        row = bytearray([0])
        for x in range(w):
            stripe = ((x + y) // 12) % 2
            r, g, b = (int(c1[i] * (1 - t) + c2[i] * t) for i in range(3))
            if stripe:
                r, g, b = min(255, r + 18), min(255, g + 18), min(255, b + 18)
            row += bytes((r, g, b))
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 6)

    def chunk(kind, data):
        c = kind + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


def pe(path, machine=0x14C, pad=0):
    """A stand-in PE program (.exe): just the headers (32-bit 0x14c, 64-bit 0x8664)."""
    head = bytearray(b"MZ" + b"\0" * 62)
    struct.pack_into("<I", head, 0x3C, 64)
    data = bytes(head) + b"PE\0\0" + struct.pack("<H", machine) + b"\0" * (18 + pad)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def write(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if mode:
        os.chmod(path, mode)


def kv(d, ind=0):
    out = []
    for k, v in d.items():
        if isinstance(v, dict):
            out.append('%s"%s"\n%s{\n%s%s}\n' % ("\t" * ind, k, "\t" * ind, kv(v, ind + 1), "\t" * ind))
        else:
            out.append('%s"%s"\t\t"%s"\n' % ("\t" * ind, k, str(v).replace("\\", "\\\\").replace('"', '\\"')))
    return "".join(out)


def manifest(lib, appid, name, installdir, size=0, flags=4, last=0):
    write(os.path.join(lib, "steamapps", "appmanifest_%s.acf" % appid),
          kv({"AppState": {"appid": appid, "Universe": "1", "name": name, "StateFlags": flags,
                           "installdir": installdir, "LastUpdated": NOW - 86400, "LastPlayed": last,
                           "SizeOnDisk": size, "buildid": "1"}}))
    if installdir:
        os.makedirs(os.path.join(lib, "steamapps", "common", installdir), exist_ok=True)


STANDIN = os.path.join(HERE, "standin.py")


def build(W, pictures=True):
    P = {"W": W}
    S = P["steam"] = os.path.join(W, "steam")
    L2 = P["lib2"] = os.path.join(W, "lib2")
    OFF = P["offline"] = os.path.join(W, "offline-drive")
    G = P["games"] = os.path.join(W, "Games")
    os.makedirs(os.path.join(W, "dotsteam"), exist_ok=True)
    A = P["apps"] = os.path.join(W, "apps")
    B = P["bin"] = os.path.join(W, "bin")
    P["calls"] = os.path.join(W, "calls.log")
    P["state"] = os.path.join(W, "standin-state.json")
    write(os.path.join(S, "steamapps", "libraryfolders.vdf"), kv({"libraryfolders": {
        "0": {"path": S, "label": "", "apps": {"100": "1", "200": "1", "228980": "1", "1493710": "1"}},
        "1": {"path": L2, "label": "Second", "apps": {"300": "1"}},
        "2": {"path": OFF, "label": "USB", "apps": {"400": "1"}}}}))
    manifest(S, "100", "Alpha Strike", "Alpha", size=12 * 1024 ** 3, last=NOW - 3600)
    manifest(S, "200", "The Beta Run", "Beta Run", size=3 * 1024 ** 3, last=NOW - 86400 * 20)
    manifest(S, "228980", "Steamworks Common Redistributables", "Steamworks Shared")
    manifest(S, "1493710", "Proton - Experimental", "Proton - Experimental")
    write(os.path.join(S, "steamapps", "common", "Proton - Experimental", "proton"),
          "#!/bin/sh\necho proton-experimental \"$@\" >> '%s'\n" % P["calls"], 0o755)
    manifest(L2, "300", "Gamma Quest", "Gamma", size=800 * 1024 ** 2, last=0)
    pe(os.path.join(S, "steamapps", "common", "Alpha", "alpha.exe"), 0x14C)
    pe(os.path.join(S, "steamapps", "common", "Alpha", "Launcher.exe"), 0x8664, pad=4000)   # bigger, not the game
    pe(os.path.join(L2, "steamapps", "common", "Gamma", "gamma.exe"), 0x8664)
    os.makedirs(os.path.join(S, "steamapps", "compatdata", "100", "pfx", "drive_c"), exist_ok=True)
    write(os.path.join(S, "steamapps", "compatdata", "100", "config_info"),
          "10.0-1\n%s/compatibilitytools.d/GE-Proton10-1/files/share/fonts/\n" % S)
    os.makedirs(os.path.join(S, "steamapps", "compatdata", "200"), exist_ok=True)          # native
    os.makedirs(os.path.join(L2, "steamapps", "compatdata", "300", "pfx", "drive_c"), exist_ok=True)
    tool = os.path.join(S, "compatibilitytools.d", "GE-Proton10-1")
    write(os.path.join(tool, "compatibilitytool.vdf"), kv({"compatibilitytools": {"compat_tools": {
        "GE-Proton10-1": {"install_path": ".", "display_name": "GE-Proton10-1", "from_oslist": "windows",
                          "to_oslist": "linux"}}}}))
    write(os.path.join(tool, "proton"), "#!/bin/sh\n# stand-in; reads PROTON_USE_WOW64 like the real one\n"
          "echo ge-proton \"$@\" STEAM_COMPAT_DATA_PATH=$STEAM_COMPAT_DATA_PATH"
          " >> '%s'\n" % P["calls"], 0o755)
    write(os.path.join(S, "config", "config.vdf"), kv({"InstallConfigStore": {"Software": {"Valve": {"Steam": {
        "CompatToolMapping": {"0": {"name": "GE-Proton10-1", "config": "", "priority": "75"},
                              "300": {"name": "proton_experimental", "config": "", "priority": "250"}}}}}}}))
    write(os.path.join(S, "config", "loginusers.vdf"), kv({"users": {
        "76561197960265729": {"AccountName": "alice", "PersonaName": "alice", "MostRecent": "0", "Timestamp": "1"},
        "76561197960265730": {"AccountName": "jdoe", "PersonaName": "jdoe", "MostRecent": "1", "Timestamp": "2"}}}))
    u1 = os.path.join(S, "userdata", "1", "config")
    write(os.path.join(u1, "localconfig.vdf"), kv({"UserLocalConfigStore": {"Software": {"Valve": {"Steam": {
        "apps": {"100": {"Playtime": "99999", "LastPlayed": str(NOW)}}}}}}}))
    u2 = P["user"] = os.path.join(S, "userdata", "2", "config")
    write(os.path.join(u2, "localconfig.vdf"), kv({"UserLocalConfigStore": {
        "SharedAuth": {"token": SECRET}, "apptickets": {"100": SECRET},
        "Software": {"Valve": {"Steam": {"apps": {
            "100": {"Playtime": "754", "Playtime2wks": "95", "LastPlayed": str(NOW - 3600),
                    "LaunchOptions": "PROTON_LOG=1 %command%", "cloud": {"last_sync": "1"}},
            "200": {"Playtime": "30", "LastPlayed": str(NOW - 86400 * 20)},
            "300": {"LaunchOptions": "nfua-games --run %command%"},
            "700": {"Playtime": "5", "LastPlayed": str(NOW - 86400 * 400)},
            "710": {"LastPlayed": str(NOW - 86400 * 401)},
            "730": {"Playtime": "120", "LastPlayed": str(NOW - 86400 * 800)},
            "750": {"LastPlayed": str(NOW - 86400 * 2)}}}}}}}))
    from nfua_games import appinfo
    os.makedirs(os.path.join(S, "appcache"), exist_ok=True)
    with open(os.path.join(S, "appcache", "appinfo.vdf"), "wb") as f:
        f.write(appinfo.dumps({
            100: {"common": {"name": "Alpha Strike", "type": "Game", "oslist": "windows"},
                  "config": {"launch": {"0": {"executable": "alpha.exe", "config": {"oslist": "windows"}},
                                        "1": {"executable": "alpha.sh", "config": {"oslist": "linux"}}}}},
            200: {"common": {"name": "The Beta Run", "type": "game", "oslist": "windows,linux"}},
            400: {"common": {"name": "Delta Drive", "type": "game", "oslist": "linux"}},
            700: {"common": {"name": "Owned Unplayed", "type": "game", "oslist": "windows"}},
            710: {"common": {"name": "Bonus Pack", "type": "DLC"}},
            730: {"common": {"name": "Old Classic", "type": "Game", "oslist": "windows,macos,linux"}},
            740: {"common": {"name": "Store Only", "type": "game"}},
            750: {"common": {"name": "Some Runtime", "type": "Tool"}}}))
    other = os.path.join(W, "Other")
    write(os.path.join(other, "delta.exe"), "MZ stand-in\n")
    with open(os.path.join(u2, "shortcuts.vdf"), "wb") as f:
        f.write(vdf.dumps_binary({"shortcuts": {"0": {"appid": 3000000001, "AppName": "Delta Arcade",
                                                       "Exe": '"%s"' % os.path.join(other, "delta.exe"),
                                                       "StartDir": '"%s"' % other, "LaunchOptions": "-windowed",
                                                       "LastPlayTime": NOW - 7200}}}))
    cache = os.path.join(S, "appcache", "librarycache")
    if pictures:
        png(os.path.join(cache, "100", "a" * 40, "library_600x900.jpg"), 120, 180, "alpha")
        png(os.path.join(cache, "100", "b" * 40, "library_hero.jpg"), 384, 124, "alpha-hero")
        png(os.path.join(cache, "100", "logo.png"), 160, 60, "alpha-logo")
        png(os.path.join(cache, "100", "c" * 40 + ".jpg"), 32, 32, "alpha-icon")
        png(os.path.join(cache, "300_library_600x900.jpg"), 120, 180, "gamma")
        png(os.path.join(cache, "200", "d" * 40, "library_header.jpg"), 230, 108, "beta-header")
        png(os.path.join(u2, "grid", "200p.png"), 120, 180, "beta-own")
        png(os.path.join(cache, "730", "e" * 40, "library_600x900.jpg"), 120, 180, "old-classic")
    # Games folder
    ep = os.path.join(G, "Epsilon")
    os.makedirs(os.path.join(ep, "prefix", "pfx", "drive_c"), exist_ok=True)
    pe(os.path.join(ep, "Epsilon.exe"), 0x14C)
    lay = P["layers"] = os.path.join(W, "vulkan-layers")
    write(os.path.join(lay, "MangoHud.x86_64.json"), json.dumps({"file_format_version": "1.0.0", "layer": {
        "name": "VK_LAYER_MANGOHUD_overlay_x86_64", "library_path": "/usr/lib/x86_64-linux-gnu/mangohud/libMangoHud.so"}}))
    write(os.path.join(ep, "scripts", "Epsilon.WidescreenFix.asi"), "asi\n")
    write(os.path.join(ep, "scripts", "Epsilon.WidescreenFix.ini"), "[x]\n")
    write(os.path.join(G, "Epsilon.sh"), "#!/bin/sh\n# Locate Proton-GE first\nPROTON=$(ls -td ~/.steam/root/compatibilitytools.d/GE-Proton* | head -1)\n"
          "echo epsilon-started MANGOHUD=$MANGOHUD DXVK_FRAME_RATE=$DXVK_FRAME_RATE CFG=$MANGOHUD_CONFIG X=$EXTRA_X"
          " \"$@\" >> '%s'\nsleep ${GAME_SECONDS:-1}\n" % P["calls"], 0o755)
    if pictures:
        png(os.path.join(ep, "cover.png"), 120, 180, "epsilon")
    zs = os.path.join(G, "Zeta Sandbox")
    os.makedirs(os.path.join(zs, "pfx", "pfx", "drive_c"), exist_ok=True)
    write(os.path.join(zs, "pfx", "version"), "GE-Proton10-1\n")
    write(os.path.join(zs, "launch.sh"), "#!/bin/sh\n# GE-Proton10-1 in a sandbox\nexec bwrap --ro-bind / / "
          "\"$HOME/.steam/root/compatibilitytools.d/GE-Proton10-1/proton\" run zeta.exe\n", 0o755)
    eta = os.path.join(G, "Eta Setup")
    write(os.path.join(eta, "Eta.exe"), "MZ\n")
    write(os.path.join(eta, "unins000.exe"), "MZ\n")
    os.makedirs(os.path.join(G, "empty-folder"), exist_ok=True)
    os.makedirs(os.path.join(G, ".hidden-thing", "pfx"), exist_ok=True)
    # menu entries
    th = os.path.join(other, "Theta")
    write(os.path.join(th, "run.sh"), "#!/bin/sh\necho theta-started >> '%s'\n" % P["calls"], 0o755)
    os.makedirs(os.path.join(th, "pfx", "pfx", "drive_c"), exist_ok=True)
    write(os.path.join(A, "theta.desktop"), "[Desktop Entry]\nType=Application\nName=Theta Legends\n"
          "Exec=\"%s\" %%u\nPath=%s\nCategories=Game;ActionGame;\n" % (os.path.join(th, "run.sh"), th))
    write(os.path.join(A, "alpha-link.desktop"), "[Desktop Entry]\nType=Application\nName=Alpha Strike\n"
          "Exec=steam steam://rungameid/100\nIcon=steam_icon_100\nCategories=Game;\n")
    write(os.path.join(A, "epsilon.desktop"), "[Desktop Entry]\nType=Application\nName=Epsilon\n"
          "Exec=%s\nPath=%s\nCategories=Game;\n" % (os.path.join(G, "Epsilon.sh"), ep))
    write(os.path.join(A, "shell.desktop"), "[Desktop Entry]\nType=Application\nName=Game Mode\n"
          "Exec=nfua-gamemode\nCategories=Game;System;\n")
    write(os.path.join(A, "remote.desktop"), "[Desktop Entry]\nType=Application\nName=Remote Play Thing\n"
          "Exec=/usr/bin/true\nCategories=Network;Game;Utility;\n")
    write(os.path.join(A, "hidden.desktop"), "[Desktop Entry]\nType=Application\nName=Hidden Game\n"
          "Exec=/usr/bin/true\nNoDisplay=true\nCategories=Game;\n")
    write(os.path.join(A, "tool.desktop"), "[Desktop Entry]\nType=Application\nName=Text Tool\n"
          "Exec=/usr/bin/true\nCategories=Utility;\n")
    # stand-in commands
    for name in ("steam", "nfua-gamemode", "nfua-presets", "nfua-overlay", "xdg-open", "secret-tool"):
        write(os.path.join(B, name), "#!/bin/sh\nexec %s '%s' %s \"$@\"\n" % (sys.executable, STANDIN, name), 0o755)
    return P


def env(P, fence=True):
    e = {"NFUA_GAMES_STEAM_ROOT": P["steam"], "NFUA_GAMES_DIR": P["games"], "NFUA_GAMES_DESKTOP_DIRS": P["apps"],
         "NFUA_GAMES_TEST_CALLS": P["calls"], "NFUA_GAMES_TEST_STATE": P["state"], "NFUA_GAMES_WAIT_START": "8",
         "PATH": P["bin"] + os.pathsep + os.environ.get("PATH", ""),
         "NFUA_GAMES_STEAM_COMM": steam_comm(P), "NFUA_GAMES_APPID_MARKER": steam_comm(P),
         "NFUA_GAMES_STEAM_EXIT_WAIT": "15",
         "NFUA_GAMES_STEAM_PIDDIR": os.path.join(P["W"], "dotsteam"),
         "NFUA_GAMES_VULKAN_LAYER_DIRS": P["layers"],
         "NFUA_COMMON_RESTART_TEST": os.path.join(P["W"], "restart-calls.jsonl")}
    if fence:
        e["NFUA_GAMES_FENCE"] = P["W"]
    return e


def apply(P, fence=True):
    os.environ.update(env(P, fence))


def steam_comm(P):
    """The stand-in Steam's process name for this test folder only (a stand-in of another run or
    another suite is never taken for "Steam is running")."""
    import hashlib
    return "nfst" + hashlib.sha1(os.path.realpath(P["W"]).encode()).hexdigest()[:10]


def fake_steam(P):
    """A process that looks like a running Steam client to the Game Library (its comm is
    $NFUA_GAMES_STEAM_COMM); the stand-in `steam -shutdown` ends it by its pid."""
    import json
    import subprocess
    comm = steam_comm(P)
    code = ("import ctypes, signal, time\n"
            "ctypes.CDLL(None).prctl(1, signal.SIGKILL)\n"          # PR_SET_PDEATHSIG: ends with the test
            "open('/proc/self/comm','w').write(%r)\ntime.sleep(300)" % comm)
    p = subprocess.Popen([sys.executable, "-c", code], start_new_session=True)
    st = {}
    if os.path.exists(P["state"]):
        with open(P["state"]) as f:
            st = json.load(f)
    st["steam_pid"] = p.pid
    with open(P["state"], "w") as f:
        json.dump(st, f)
    end = time.monotonic() + 5
    while time.monotonic() < end:
        try:
            with open("/proc/%d/comm" % p.pid) as f:
                if f.read().strip() == comm:
                    break
        except OSError:
            pass
        time.sleep(0.02)
    return p


def calls(P):
    try:
        with open(P["calls"], encoding="utf-8") as f:
            return [line.rstrip("\n") for line in f]
    except OSError:
        return []


def clear_calls(P):
    open(P["calls"], "w").close()


def steam_files(P):
    """{path: (size, mtime_ns, sha256)} of every file in the stand-in Steam tree (written-or-not check)."""
    import hashlib
    out = {}
    for base in (P["steam"], P["lib2"]):
        for dp, _ds, fs in os.walk(base):
            for f in fs:
                p = os.path.join(dp, f)
                st = os.stat(p)
                with open(p, "rb") as fh:
                    out[p] = (st.st_size, st.st_mtime_ns, hashlib.sha256(fh.read()).hexdigest())
    return out


_ = stat
