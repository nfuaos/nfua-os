"""H-14: what a sandboxed game reaches from the session. The bwrap words (stand-in bwrap that
knows every option and checks bind sources), launch.sh finding the display's cookie and the sound
socket at every start, and one run of the real bwrap (unprivileged) with a harmless probe in place
of the compatibility tool: the session bus, the keyring, the shell apps' sockets, the host's
/dev/shm, the raw HID devices and the other processes are not there; the display and the sound
socket are. Never a real game, never the real Games folder."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_games import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

import fixtures  # noqa: E402
import setupkit  # noqa: E402

W = os.environ["W"]
P = fixtures.build(os.path.join(W, "lib-s"))
fixtures.apply(P)
TOOL = setupkit.wire(P)
HOME = os.path.expanduser("~")
CALLS = P["calls"]

from nfua_games.setup import sandbox, write  # noqa: E402

t = Checks("sandbox")
REAL_BWRAP = "/usr/bin/bwrap"
# Unix socket paths are short (108 bytes): the stand-in runtime folder lives in its own /tmp folder.
SHORT = tempfile.mkdtemp(prefix="nfua-games-h14-", dir="/tmp")
MARK = "nfua-games-h14-%d" % os.getpid()      # the probe writes it into the sandbox's /dev/shm
RT = os.path.join(SHORT, "rt")
LISTEN = []


def listen(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    s = socket.socket(socket.AF_UNIX)
    s.bind(path)
    s.listen(4)
    LISTEN.append(s)


for name in ("bus", "keyring/control", "nfua-osd-1000.sock", "gnupg/S.gpg-agent", "openssh_agent", "pulse/native"):
    listen(os.path.join(RT, name))
os.makedirs(os.path.join(RT, "pipewire-0-folder"), exist_ok=True)
os.chmod(RT, 0o700)

FOLDER = os.path.join(P["games"], "Boxed")
PFX = os.path.join(FOLDER, "prefix")
GDIR = os.path.join(FOLDER, "game")
for d in (PFX, GDIR):
    os.makedirs(d, exist_ok=True)
EXE = os.path.join(GDIR, "Boxed.exe")
with open(EXE, "wb") as f:
    f.write(b"MZ")
XA = os.path.join(W, "cookie-a")
XB = os.path.join(W, "cookie-b")
XI = os.path.join(W, "cookie-at-install")
for x in (XA, XB, XI):
    with open(x, "wb") as f:
        f.write(b"")


def calls():
    return setupkit.calls(CALLS, "bwrap")


def reset_calls():
    open(CALLS, "w").close()


BIND = ("--bind", "--ro-bind", "--dev-bind", "--bind-try", "--ro-bind-try", "--dev-bind-try")


def binds(a, at=False):
    """(option, source, dest[, position]) of every bind word."""
    out = []
    i = 0
    while i < len(a):
        if a[i] in BIND:
            out.append((a[i], a[i + 1], a[i + 2]) + ((i,) if at else ()))
            i += 3
        elif a[i] in ("--tmpfs", "--proc", "--dev", "--dir", "--perms"):
            i += 2
        elif a[i] == "--setenv":
            i += 3
        else:
            i += 1
    return out


def under(p, root):
    return p == root or p.startswith(root.rstrip("/") + "/")


def test_words():
    env = {"HOME": HOME, "XAUTHORITY": XA, "XDG_RUNTIME_DIR": RT, "PATH": os.environ["PATH"]}
    a = sandbox.argv([PFX, GDIR], False, TOOL, None, env)
    pairs = list(zip(a, a[1:]))
    b = binds(a)
    t.eq(a[-1], "--", "the words end with --")
    t.ok(("--dev", "/dev") in pairs, "own /dev (bwrap --dev)", a)
    t.eq([x for x in b if x[1] == "/dev"], [], "the host's /dev is never bound whole", b)
    for bad in ("/dev/shm", "/dev/snd", "/dev/hidraw0", "/dev/uinput", "/dev/mem"):
        t.eq([x for x in b if under(x[1], bad) or (under(bad, x[1]) and x[1] != "/")], [],
             "%s not bound" % bad)
    devs = sorted(x[1] for x in b if x[1].startswith("/dev/"))
    t.ok(all(d in sandbox.DEVICES or d.startswith("/dev/nvidia") for d in devs),
         "only graphics, NT sync and controller devices", devs)
    t.ok("/dev/dri" in devs and "/dev/input" in devs, "graphics and controllers kept", devs)
    t.ok(("--tmpfs", "/run") in pairs, "an empty /run")
    run_at = [i for i, pr in enumerate(pairs) if pr == ("--tmpfs", "/run")][0]
    late = [x for x in binds(a, True) if under(x[2], "/run") and x[3] < run_at]
    t.eq(late, [], "nothing of /run bound before the empty /run hides it")
    t.eq(sorted(x[1] for x in b if under(x[1], RT)), [os.path.join(RT, "pulse", "native")],
         "of the runtime folder only the sound socket (no bus, keyring, agents, shell sockets)", b)
    t.ok(("--perms", "0700") in pairs and ("--dir", RT) in pairs, "an empty private runtime folder")
    t.eq([x for x in b if under(x[1], "/run") and x[1] != sandbox.UDEV and not under(x[1], RT)], [],
         "no other part of /run (system bus, ...)", b)
    t.ok(("--ro-bind-try", sandbox.UDEV) in pairs, "the device list read only (controller hot plug)")
    for flag in ("--unshare-pid", "--unshare-ipc", "--new-session", "--unshare-net", "--die-with-parent"):
        t.ok(flag in a, flag)
    t.ok(("--ro-bind", XA) in pairs and a.index(XA) > a.index(os.path.realpath(HOME)),
         "the display's cookie read only, after the home folder is hidden")
    t.ok(("--ro-bind-try", sandbox.X_SOCKETS) in pairs, "the display's socket folder read only")
    t.eq([x for x in b if x[0] in ("--bind", "--bind-try")], [("--bind", os.path.realpath(PFX), os.path.realpath(PFX)),
                                                             ("--bind", os.path.realpath(GDIR), os.path.realpath(GDIR))],
         "only prefix/ and game/ writable")
    n = sandbox.argv([PFX], True, None, None, env)
    t.ok("--unshare-net" not in n and "--unshare-pid" in n and "--unshare-ipc" in n,
         "network on: still own processes and IPC")
    r = os.path.realpath("/etc/resolv.conf")
    t.eq(("--ro-bind", r) in list(zip(n, n[1:])), r.startswith("/run/") and os.path.isfile(r),
         "network on: the resolver file kept when it lives in /run")
    t.ok(("--ro-bind", r) not in pairs or not r.startswith("/run/"), "network off: no resolver file")
    e2 = dict(env)
    e2.pop("XAUTHORITY")
    home_cookie = os.path.join(HOME, ".Xauthority")
    with open(home_cookie, "wb") as f:
        f.write(b"")
    try:
        m = sandbox.argv([PFX], False, None, None, e2)
        t.ok(("--ro-bind", home_cookie) in list(zip(m, m[1:])), "no XAUTHORITY: the home folder's cookie")
    finally:
        os.remove(home_cookie)
    e3 = dict(env, XAUTHORITY=os.path.join(W, "gone"))
    t.ok(os.path.join(W, "gone") not in sandbox.argv([PFX], False, None, None, e3), "a missing cookie is left out")


def launcher(network=False):
    old = os.environ.get("XAUTHORITY")
    os.environ["XAUTHORITY"] = XI          # what the old code baked in at install time
    try:
        text = write.launcher_text("Boxed", EXE, FOLDER, TOOL, None,
                                   {"on": True, "network": network, "writable": [PFX, GDIR]})
    finally:
        if old is None:
            os.environ.pop("XAUTHORITY", None)
        else:
            os.environ["XAUTHORITY"] = old
    path = os.path.join(FOLDER, "launch.sh")
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, 0o755)
    return path, text


def run_launch(path, **env):
    e = dict(os.environ, MANGOHUD="0", XDG_RUNTIME_DIR=RT)
    e.update(env)
    return subprocess.run(["bash", path], capture_output=True, text=True, timeout=30, env=e, cwd=W)


def test_launcher():
    path, text = launcher()
    t.ok(XI not in text, "launch.sh does not keep the install-time cookie path")
    t.ok(RT not in text, "launch.sh does not keep the install-time runtime folder")
    for x in (XA, XB):
        reset_calls()
        r = run_launch(path, XAUTHORITY=x)
        bw = calls()
        a = bw[-1]["args"] if bw else []
        pairs = list(zip(a, a[1:]))
        t.ok(r.returncode == 0 and bw, "launch.sh runs (every bwrap word known to the stand-in)", r.stderr[-400:])
        t.ok(("--ro-bind", x) in pairs and XI not in a, "the cookie of this start: %s" % os.path.basename(x), a)
        t.ok(("--ro-bind", os.path.join(RT, "pulse", "native")) in pairs and ("--dir", RT) in pairs,
             "the sound socket of this start")
        t.eq(sorted(s for _o, s, _d in binds(a) if under(s, RT)), [os.path.join(RT, "pulse", "native")],
             "nothing else of the runtime folder")
        t.ok(("--ro-bind", os.path.dirname(os.path.join(TOOL, "proton"))) in pairs,
             "the compatibility tool really used is shown read only")
        t.ok(a.index("--") > max(i for i, w in enumerate(a) if w == "--ro-bind"), "every bind before --")
        py = sandbox.argv([PFX, GDIR], False, TOOL, None, dict(os.environ, XAUTHORITY=x, XDG_RUNTIME_DIR=RT))
        extra = ["--ro-bind", TOOL, TOOL]
        t.eq(a[:a.index("--")], py[1:-1] + extra, "launch.sh builds the same words as the setup steps (+ the tool)")
    reset_calls()
    r = run_launch(path, XAUTHORITY="", HOME=HOME)
    a = calls()[-1]["args"] if calls() else []
    t.ok(r.returncode == 0 and os.path.join(HOME, ".Xauthority") not in a, "no cookie anywhere: none bound")
    path, text = launcher(network=True)
    reset_calls()
    r = run_launch(path, XAUTHORITY=XA)
    a = calls()[-1]["args"] if calls() else []
    res = os.path.realpath("/etc/resolv.conf")
    t.ok(r.returncode == 0 and "--unshare-net" not in a
         and (("--ro-bind", res) in list(zip(a, a[1:]))) == (res.startswith("/run/") and os.path.isfile(res)),
         "network on: the resolver file found at the start", r.stderr[-300:])


PROBE = r'''#!/usr/bin/python3 -I
import ctypes, glob, json, os, socket, sys
uid = os.getuid()
def conn(p):
    s = socket.socket(socket.AF_UNIX)
    try:
        s.connect(p)
        return True
    except OSError:
        return False
    finally:
        s.close()
rt = os.environ.get("XDG_RUNTIME_DIR", "")
real = "/run/user/%d" % uid
shm_ok = True
try:
    open("/dev/shm/" + os.environ["NFUA_H14_MARK"], "w").write("x")
except OSError:
    shm_ok = False
x = None
if os.environ.get("DISPLAY"):
    try:
        lib = ctypes.CDLL("libX11.so.6")
        lib.XOpenDisplay.restype = ctypes.c_void_p
        x = bool(lib.XOpenDisplay(None))
    except OSError:
        x = None
d = {"args": sys.argv[1:], "rt": sorted(os.listdir(rt)) if os.path.isdir(rt) else None,
     "sound": conn(os.path.join(rt, "pulse", "native")),
     "real_bus": os.path.exists(real + "/bus"), "real_keyring": os.path.exists(real + "/keyring"),
     "real_nfua": glob.glob(real + "/nfua-*"), "system_bus": os.path.exists("/run/dbus/system_bus_socket"),
     "shm": sorted(os.listdir("/dev/shm")), "shm_writable": shm_ok,
     "dev": sorted(os.listdir("/dev")), "pids": sorted(int(p) for p in os.listdir("/proc") if p.isdigit()),
     "pid1": open("/proc/1/comm").read().strip(),
     "ns": [os.readlink("/proc/self/ns/" + n) for n in ("pid", "ipc")],
     "home": sorted(os.listdir(os.path.expanduser("~"))), "x": x, "sandbox": os.environ.get("NFUA_GAMES_SANDBOX"),
     "cookie": os.environ.get("XAUTHORITY", ""), "cookie_seen": os.path.isfile(os.environ.get("XAUTHORITY", "") or "/-")}
print("PROBE " + json.dumps(d))
'''


def test_real_bwrap():
    if not os.access(REAL_BWRAP, os.X_OK):
        t.ok(True, "SKIPPED: no real bwrap on this system")
        return
    tool = os.path.join(SHORT, "tool")
    os.makedirs(tool, exist_ok=True)
    with open(os.path.join(tool, "proton"), "w") as f:
        f.write(PROBE)
    os.chmod(os.path.join(tool, "proton"), 0o755)
    text = write.launcher_text("Boxed", EXE, FOLDER, tool, None, {"on": True, "network": False, "writable": [PFX, GDIR]})
    standin = sandbox.bwrap()
    t.ok(text.count(standin) == 1, "one bwrap on the exec line")
    path = os.path.join(FOLDER, "launch.sh")
    with open(path, "w") as f:
        f.write(text.replace(standin, REAL_BWRAP))
    cookie = os.environ.get("XAUTHORITY") or ""
    env = {}
    if cookie and os.path.isfile(cookie):
        env["XAUTHORITY"] = shutil.copy(cookie, os.path.join(W, "cookie-real"))  # another path than at install
    r = run_launch(path, NFUA_H14_MARK=MARK, **env)
    line = [ln for ln in r.stdout.splitlines() if ln.startswith("PROBE ")]
    if r.returncode != 0 and not line and "bwrap:" in r.stderr and ("uid map" in r.stderr or "namespace" in r.stderr):
        t.ok(True, "SKIPPED: unprivileged bwrap not allowed here", r.stderr[-300:])
        return
    t.ok(r.returncode == 0 and line, "the real bwrap ran the probe", (r.returncode, r.stderr[-600:]))
    if not line:
        return
    d = json.loads(line[0][6:])
    host_ns = [os.readlink("/proc/self/ns/" + n) for n in ("pid", "ipc")]
    real_rt = "/run/user/%d" % os.getuid()
    t.eq(d["args"], ["run", EXE], "the probe got the game's program")
    t.eq(d["sandbox"], "1", "it ran inside")
    t.eq(d["rt"], ["pulse"], "runtime folder: only the sound socket (no bus, keyring, agents, shell sockets)")
    t.ok(d["sound"], "the sound socket answers inside")
    t.ok(not d["real_bus"] and not d["real_keyring"] and d["real_nfua"] == [] and not d["system_bus"],
         "the real session bus (%s on the host), keyring, shell sockets and system bus are not there"
         % ("there" if os.path.exists(real_rt + "/bus") else "absent"), d)
    host_shm = os.listdir("/dev/shm")
    t.ok(d["shm"] == [MARK] and d["shm_writable"], "own empty /dev/shm, writable (host has %d entries)"
         % len(host_shm), d["shm"])
    t.ok(MARK not in host_shm, "... what a game writes there never reaches the host's")
    t.ok(not [n for n in d["dev"] if n.startswith(("hidraw", "snd", "uinput", "mem", "sd", "nvme", "kmsg"))],
         "no raw HID, sound card, disk or kernel devices", d["dev"])
    t.eq([n for n in ("dri", "input") if os.path.exists("/dev/" + n) and n not in d["dev"]], [],
         "graphics and controller devices of the host kept")
    t.ok(not [n for n in os.listdir("/dev") if n.startswith("nvidia") and n not in d["dev"]],
         "every vendor GPU driver node of the host kept", d["dev"])
    t.ok(len(d["pids"]) <= 3 and d["pid1"] == "bwrap", "own process namespace: only the sandbox's processes",
         d["pids"])
    t.ok(d["ns"][0] != host_ns[0] and d["ns"][1] != host_ns[1], "own pid and IPC namespaces", (d["ns"], host_ns))
    t.ok("Desktop" not in d["home"] and "Downloads" not in d["home"], "the home folder is the empty one",
         d["home"])
    if env.get("XAUTHORITY"):
        t.ok(d["cookie"] == env["XAUTHORITY"] and d["cookie_seen"], "the cookie path of this start is inside")
    if d["x"] is not None:
        t.ok(d["x"], "the display answers inside the sandbox (cookie found at the start)")
    else:
        t.ok(True, "no display in this run: the X check is left out")


def test_installer_binds():
    """Hardware P1-4: sandbox.wrap() binds installer_path cleanly (subdir whole ro, shared dir
    only installer + sibling .bin/.cab/.pak/.msi archives, keeping unrelated $HOME/Downloads hidden)."""
    dl = os.path.join(HOME, "Downloads")
    sub = os.path.join(dl, "GOG_Pack")
    ext = os.path.join(W, "media-usb", "GameDisc")
    ssh = os.path.join(HOME, ".ssh")
    for d in (dl, sub, ext, ssh):
        os.makedirs(d, exist_ok=True)
    setup_dl = os.path.join(dl, "setup_cyber.exe")
    sib_bin = os.path.join(dl, "setup_cyber-1.bin")
    sib_cab = os.path.join(dl, "data1.cab")
    sib_pak = os.path.join(dl, "assets.pak")
    sib_msi = os.path.join(dl, "extra.msi")
    secret_pdf = os.path.join(dl, "bank_statement.pdf")
    other_exe = os.path.join(dl, "other_tool.exe")
    ssh_key = os.path.join(ssh, "id_rsa")
    setup_sub = os.path.join(sub, "setup.exe")
    sub_bin = os.path.join(sub, "setup-1.bin")
    setup_ext = os.path.join(ext, "setup.exe")
    ext_bin = os.path.join(ext, "disc1.bin")
    for p, content in ((setup_dl, b"MZ-dl"), (sib_bin, b"BIN1"), (sib_cab, b"CAB1"), (sib_pak, b"PAK1"),
                       (sib_msi, b"MSI1"), (secret_pdf, b"SECRET"), (other_exe, b"OTHER"), (ssh_key, b"PRIV"),
                       (setup_sub, b"MZ-sub"), (sub_bin, b"SUBBIN"), (setup_ext, b"MZ-ext"), (ext_bin, b"EXTBIN")):
        with open(p, "wb") as f:
            f.write(content)

    env = {"HOME": HOME, "XAUTHORITY": XA, "XDG_RUNTIME_DIR": RT, "PATH": os.environ["PATH"]}
    # 1) Installer directly in ~/Downloads: file + sibling archives bound, NOT ~/Downloads itself
    w_dl = sandbox.wrap([TOOL + "/proton", "run", setup_dl], [PFX, GDIR], tool_path=TOOL, environ=env,
                        installer_path=setup_dl)
    ro_dl = [x[1] for x in binds(w_dl) if x[0] == "--ro-bind"]
    t.ok(os.path.realpath(setup_dl) in ro_dl, "Downloads installer: setup exe bound read-only", ro_dl)
    for sib in (sib_bin, sib_cab, sib_pak, sib_msi):
        t.ok(os.path.realpath(sib) in ro_dl, "Downloads installer: sibling %s bound" % os.path.basename(sib))
    t.ok(os.path.realpath(dl) not in ro_dl, "Downloads folder itself is NOT bound whole", ro_dl)
    t.ok(os.path.realpath(HOME) not in ro_dl, "HOME itself is NOT bound", ro_dl)
    t.ok(os.path.realpath(secret_pdf) not in ro_dl and os.path.realpath(other_exe) not in ro_dl,
         "unrelated files in Downloads are NOT bound")

    # 2) Installer in a dedicated subfolder ~/Downloads/GOG_Pack: whole subfolder bound ro
    w_sub = sandbox.wrap([TOOL + "/proton", "run", setup_sub], [PFX, GDIR], tool_path=TOOL, environ=env,
                         installer_path=setup_sub)
    ro_sub = [x[1] for x in binds(w_sub) if x[0] == "--ro-bind"]
    t.ok(os.path.realpath(sub) in ro_sub, "subfolder in Downloads: subfolder bound read-only", ro_sub)
    t.ok(os.path.realpath(dl) not in ro_sub, "... parent Downloads still hidden")

    # 3) Installer on an external folder (outside HOME, e.g. /tmp/... or /run/media/...): dir bound ro
    w_ext = sandbox.wrap([TOOL + "/proton", "run", setup_ext], [PFX, GDIR], tool_path=TOOL, environ=env,
                         installer_path=setup_ext)
    ro_ext = [x[1] for x in binds(w_ext) if x[0] == "--ro-bind"]
    t.ok(os.path.realpath(ext) in ro_ext, "external installer folder bound read-only", ro_ext)

    # 4) Real bwrap verification (when unprivileged bwrap works here)
    if not os.access(REAL_BWRAP, os.X_OK):
        return
    probe_cmd = [sys.executable, "-I", "-c",
                 "import json,os,sys; p=sys.argv[1]; "
                 "print('INST ' + json.dumps({k: os.path.isfile(k) for k in sys.argv[1:]}))"]
    for label, inst, check_yes, check_no in (
        ("Downloads root", setup_dl, [setup_dl, sib_bin, sib_cab, sib_pak, sib_msi], [secret_pdf, other_exe, ssh_key]),
        ("Downloads subdir", setup_sub, [setup_sub, sub_bin], [secret_pdf, ssh_key]),
        ("External folder", setup_ext, [setup_ext, ext_bin], [secret_pdf, ssh_key]),
    ):
        words = sandbox.wrap(probe_cmd + check_yes + check_no, [PFX, GDIR], tool_path=TOOL, environ=env,
                             installer_path=inst)
        real_words = [REAL_BWRAP] + words[1:]
        r = subprocess.run(real_words, capture_output=True, text=True, timeout=20, env=env)
        line = [ln for ln in r.stdout.splitlines() if ln.startswith("INST ")]
        if r.returncode != 0 and not line and "bwrap:" in r.stderr and ("uid map" in r.stderr or "namespace" in r.stderr):
            t.ok(True, "SKIPPED real bwrap (%s): unprivileged bwrap unavailable" % label)
            continue
        t.ok(r.returncode == 0 and line, "real bwrap (%s) ran probe" % label, r.stderr[-300:])
        if line:
            got = json.loads(line[0][5:])
            t.ok(all(got[p] for p in check_yes), "real bwrap (%s): installer & archives readable" % label, got)
            t.ok(not any(got[p] for p in check_no), "real bwrap (%s): unrelated Downloads/.ssh hidden" % label, got)


try:
    for fn in (test_words, test_launcher, test_real_bwrap, test_installer_binds):
        t.section(fn)
finally:
    for s in LISTEN:
        s.close()
    if os.path.isfile("/dev/shm/" + MARK):      # only with a broken sandbox: never leave it on the host
        os.remove("/dev/shm/" + MARK)
    if os.path.basename(SHORT).startswith("nfua-games-h14-") and os.path.dirname(SHORT) == "/tmp":
        shutil.rmtree(SHORT, ignore_errors=True)
sys.exit(t.finish())
