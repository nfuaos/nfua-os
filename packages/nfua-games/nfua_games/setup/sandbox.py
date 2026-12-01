"""The sandbox for files from an untrusted source (bwrap, installed with the system): everything
read only, the home folder hidden behind an empty one, only the game's prefix/ and game/
writable, no network unless the user allowed it. The compatibility tool, Steam's folder (Proton
reads it), the overlay's settings and the user's fonts are shown read only inside.

What a game reaches from the session (H-14): its own /dev with only the graphics devices
(/dev/dri, the vendor GPU driver nodes /dev/nvidia*, /dev/ntsync) and the controllers
(/dev/input: only the nodes the user may open, normally game pads) plus an empty private
/dev/shm; an empty /run with the device database (/run/udev, read only), an empty runtime
folder holding only the sound socket (pulse/native) and, with network, the resolver file; the
display's socket folder and its cookie; own process and IPC namespaces and its own session (no
terminal). So the session bus, the keyring, the ssh / gpg agents, the shell apps' sockets, the
system bus, the host's shared memory, the raw HID devices (mouse / lighting firmware) and the
other processes stay out of reach.

The display's cookie and the runtime folder change with each sign-in, so launch.sh finds them at
every start (shell_lines); the setup steps run now and use session() directly.
"""
import glob
import os
import shutil
import stat

# Bound only when present (bwrap's *-try): graphics, the NT sync driver, the controllers.
DEVICES = ("/dev/dri", "/dev/nvidiactl", "/dev/nvidia-modeset", "/dev/nvidia-uvm", "/dev/nvidia-uvm-tools",
           "/dev/nvidia-caps", "/dev/ntsync", "/dev/input")
GPU_NODES = "/dev/nvidia[0-9]*"
X_SOCKETS = "/tmp/.X11-unix"
UDEV = "/run/udev"
SOUND = os.path.join("pulse", "native")
ARRAY = "NFUA_SB"


def bwrap():
    return shutil.which("bwrap")


def visible(tool_path=None, steam_root=None, environ=None):
    """Folders of the home folder shown read only inside the sandbox (those that exist now)."""
    env = os.environ if environ is None else environ
    home = os.path.expanduser("~")
    cands = [tool_path, steam_root,
             os.path.join(env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "MangoHud"),
             os.path.join(home, ".local", "share", "fonts")]
    out = []
    for c in cands:
        if c and os.path.exists(c):
            r = os.path.realpath(c)
            if r not in out:
                out.append(r)
    return out


def base(writable, network=False, tool_path=None, steam_root=None, environ=None):
    """The bwrap words that do not depend on the sign-in (no trailing "--"), or None without bwrap."""
    bw = bwrap()
    if not bw:
        return None
    home = os.path.realpath(os.path.expanduser("~"))
    a = [bw, "--ro-bind", "/", "/", "--dev", "/dev"]
    for d in DEVICES:
        a += ["--dev-bind-try", d, d]
    a += ["--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", "/run", "--ro-bind-try", UDEV, UDEV,
          "--tmpfs", home, "--ro-bind-try", X_SOCKETS, X_SOCKETS]
    for p in visible(tool_path, steam_root, environ):
        a += ["--ro-bind", p, p]
    for w in writable:
        r = os.path.realpath(w)
        a += ["--bind", r, r]
    if not network:
        a.append("--unshare-net")
    a += ["--unshare-pid", "--unshare-ipc", "--new-session", "--die-with-parent",
          "--setenv", "NFUA_GAMES_SANDBOX", "1"]
    return a


def runtime_dir(environ=None):
    env = os.environ if environ is None else environ
    return env.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid()


def session(network=False, environ=None):
    """The words for this sign-in, found now (the same rules as shell_lines)."""
    env = os.environ if environ is None else environ
    w = []
    for d in sorted(glob.glob(GPU_NODES)):
        w += ["--dev-bind", d, d]
    xa = env.get("XAUTHORITY") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".Xauthority")
    if os.path.isfile(xa):
        w += ["--ro-bind", xa, xa]
    rt = runtime_dir(env)
    w += ["--perms", "0700", "--dir", rt]
    snd = os.path.join(rt, SOUND)
    try:
        if stat.S_ISSOCK(os.stat(snd).st_mode):
            w += ["--ro-bind", snd, snd]
    except OSError:
        pass
    if network:
        r = os.path.realpath("/etc/resolv.conf")
        if r.startswith("/run/") and os.path.isfile(r):
            w += ["--ro-bind", r, r]
    return w


def argv(writable, network=False, tool_path=None, steam_root=None, environ=None):
    """The bwrap words that go in front of a command, or None when bwrap is not installed."""
    a = base(writable, network, tool_path, steam_root, environ)
    if a is None:
        return None
    return a + session(network, environ) + ["--"]


def shell_lines(network=False):
    """bash lines for launch.sh that build the array NFUA_SB at every start: session() in the
    shell, plus the folder of the compatibility tool really used ($PROTON, after its fallback)."""
    lines = [
        "# Sandbox parts of this sign-in, found at every start: the display's cookie, the sound socket.",
        "%s=()" % ARRAY,
        'for d in %s; do [ -e "$d" ] && %s+=(--dev-bind "$d" "$d"); done' % (GPU_NODES, ARRAY),
        'XA="${XAUTHORITY:-$HOME/.Xauthority}"',
        '[ -f "$XA" ] && %s+=(--ro-bind "$XA" "$XA")' % ARRAY,
        'RT="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"',
        '%s+=(--perms 0700 --dir "$RT")' % ARRAY,
        '[ -S "$RT/%s" ] && %s+=(--ro-bind "$RT/%s" "$RT/%s")' % (SOUND, ARRAY, SOUND, SOUND),
    ]
    if network:
        lines += ['R=$(readlink -f /etc/resolv.conf)',
                  'case "$R" in /run/*) [ -f "$R" ] && %s+=(--ro-bind "$R" "$R");; esac' % ARRAY]
    lines += ['[ -e "$PROTON" ] && T=$(dirname "$PROTON") && %s+=(--ro-bind "$T" "$T")' % ARRAY]
    return lines
