"""Rebrand phase 2b (launcher/install.sh + launcher/migrate.py) in throwaway homes only:
old install -> new ids (old launchers left alone, nothing written under an old name since wave 2c,
mimeapps.list values mapped in place, helper, autostarts),
a second run changes nothing, a half-done earlier run is finished the same way, --undo (the copy
from before when nothing changed since, else in place), and a copy of the real mimeapps.list's
shape (read only; the real file must stay unchanged).  No Qt.
        python3 tests/rename2b_test.py"""
import hashlib
import os
import pwd
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SB = tempfile.mkdtemp(prefix="exp-rename2b-", dir=os.path.expanduser("~/.cache"))
fails, count = [], [0]


def check(name, cond, extra=""):
    count[0] += 1
    if not cond or os.environ.get("V"):
        print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  " + repr(extra)[:600]), flush=True)
    if not cond:
        fails.append(name)


OLD, NEW = "win10explorer.desktop", "nfua-explorer.desktop"
OLDPC, NEWPC = "win10explorer-this-pc.desktop", "nfua-explorer-this-pc.desktop"
MAP = {OLD: NEW, OLDPC: NEWPC}
TYPES = ["inode/directory", "application/zip", "application/x-tar", "application/x-compressed-tar",
         "application/x-xz-compressed-tar", "application/x-bzip-compressed-tar", "application/x-bzip2-compressed-tar",
         "application/x-zstd-compressed-tar", "application/x-7z-compressed", "application/vnd.rar", "application/x-rar",
         "x-scheme-handler/smb", "x-scheme-handler/sftp", "x-scheme-handler/ssh"]
# the real file's shape: other apps' rows around the 14 Explorer rows, a comment, an Added Associations
# list that holds the old id among others, one that already has both ids, CRLF-free, no final newline issue
MIME = ("[Default Applications]\n"
        "text/html=google-chrome.desktop\n"
        "x-scheme-handler/http=google-chrome.desktop\n"
        "# the shell's file manager\n"
        + "".join("%s=%s\n" % (t, OLD) for t in TYPES) +
        "text/plain=win10notepad.desktop\n"
        "image/png=win10photoviewer.desktop\n"
        "\n[Added Associations]\n"
        "inode/directory=%s;thunar.desktop;\n" % OLD +
        "application/zip=org.gnome.FileRoller.desktop;%s;%s;\n" % (OLD, NEW) +
        "video/mp4=mpv.desktop;\n"
        "\n[Removed Associations]\n"
        "inode/directory=org.kde.dolphin.desktop;\n")
OLD_LAUNCHER = ("[Desktop Entry]\nType=Application\nName=File Explorer\nExec=/usr/bin/python3 /x/run.py %u\n"
                "Icon=win10explorer\nStartupWMClass=win10explorer\n")
HELPERS_RC = "WebBrowser=google-chrome\nFileManager=win10explorer\nTerminalEmulator=xfce4-terminal\n"


def home(name):
    h = os.path.join(SB, name)
    for d in (".local/share/applications", ".local/share/xfce4/helpers", ".config/autostart", ".config/xfce4"):
        os.makedirs(os.path.join(h, d), exist_ok=True)
    return h


def p(h, rel):
    return os.path.join(h, rel)


def rd(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def wr(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def old_install(h, mime=MIME):
    wr(p(h, ".local/share/applications/" + OLD), OLD_LAUNCHER)
    wr(p(h, ".local/share/applications/" + OLDPC), OLD_LAUNCHER.replace("Icon=win10explorer", "Icon=win10explorer-this-pc"))
    wr(p(h, ".config/mimeapps.list"), mime)
    wr(p(h, ".config/xfce4/helpers.rc"), HELPERS_RC)
    wr(p(h, ".local/share/xfce4/helpers/win10explorer.desktop"), "[Desktop Entry]\nType=X-XFCE-Helper\nName=Explorer\n")
    wr(p(h, ".config/autostart/win10explorer-fmproxy.desktop"), "[Desktop Entry]\nExec=/x/fmproxy.py\n")
    wr(p(h, ".config/autostart/win10explorer-background.desktop"), "[Desktop Entry]\nExec=/x/run.py --background\n")


def run(h, *args):
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    import exwire  # noqa: F401
    from nfua_common import automation
    env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_") and not automation.is_marker(k)}
    env.update(HOME=h, XDG_DATA_HOME=p(h, ".local/share"), XDG_CONFIG_HOME=p(h, ".config"))   # ids: the library's rows
    return subprocess.run(["bash", os.path.join(ROOT, "launcher/install.sh"), *args], env=env,
                          capture_output=True, text=True, timeout=120)


def mapped(text, m):
    """What a correct rewrite gives: each value list with the ids mapped in place, no doubles."""
    out = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\n")
        if "=" in body and not body.startswith(("#", "[")) and any(v in m for v in body.split("=", 1)[1].split(";")):
            k, vals = body.split("=", 1)
            seen, new = set(), []
            for v in vals.split(";"):
                w = m.get(v, v)
                if w and w in seen:
                    continue
                seen.add(w)
                new.append(w)
            body = k + "=" + ";".join(new)
        out.append(body + line[len(line.rstrip("\n")):])
    return "".join(out)


def snapshot(h):
    out = {}
    for dp, _d, fs in os.walk(h):
        if "install-backup" in dp:
            continue
        for f in fs:
            full = os.path.join(dp, f)
            if f.endswith(".cache") or "mimeinfo" in f:
                continue
            out[os.path.relpath(full, h)] = rd(full) if not full.endswith(".png") else os.path.getsize(full)
    return out


def entry(text):
    d = {}
    for line in (text or "").splitlines():
        if "=" in line and not line.startswith("["):
            k, v = line.split("=", 1)
            d[k] = v
    return d


# ---------------------------------------------------------------- A: an old install -> new ids
A = home("a")
old_install(A)
r = run(A)
check("install.sh over an old install ends without error", r.returncode == 0, (r.stdout[-400:], r.stderr[-400:]))
apps = p(A, ".local/share/applications/")
n, npc, o, opc = (entry(rd(apps + f)) for f in (NEW, NEWPC, OLD, OLDPC))
check("new launchers written, visible, new icons, window class nfua-explorer",
      n.get("Icon") == "nfua-explorer" and npc.get("Icon") == "nfua-explorer-this-pc" and "NoDisplay" not in n
      and n.get("StartupWMClass") == "nfua-explorer", (n, npc))
check("old ids: nothing written under them (wave 2c); the old launchers still there are left as they were",
      rd(apps + OLD) == OLD_LAUNCHER and "X-NFUA-Renamed-To" not in (rd(apps + OLDPC) or ""), (o, opc))
mi = rd(p(A, ".config/mimeapps.list"))
check("mimeapps.list: every old value mapped in place (order kept, no doubles)", mi == mapped(MIME, MAP), (mi,))
check("... the 14 Explorer rows now name nfua-explorer.desktop, nothing names the old id",
      all("%s=%s\n" % (t, NEW) in mi for t in TYPES) and OLD not in mi)
check("... every other line byte for byte the same, same number of lines",
      len(mi.splitlines()) == len(MIME.splitlines())
      and all(a == b for a, b in zip(MIME.splitlines(), mi.splitlines()) if OLD not in a))
check("... a list that already had the new id has it once", "application/zip=org.gnome.FileRoller.desktop;%s;\n" % NEW in mi, mi)
bk = p(A, ".local/share/nfua/explorer/install-backup")
bks = [f for f in os.listdir(bk) if "mimeapps" in f]
check("... the file from before is kept in install-backup", len(bks) == 1 and rd(os.path.join(bk, bks[0])) == MIME, bks)
hr = rd(p(A, ".config/xfce4/helpers.rc"))
check("helpers.rc: FileManager=nfua-explorer, the other lines kept",
      hr == HELPERS_RC.replace("FileManager=win10explorer", "FileManager=nfua-explorer"), hr)
check("the Xfce helper nfua-explorer.desktop written (this copy's run.py), the old one moved into the backup",
      os.path.join(ROOT, "run.py") in (rd(p(A, ".local/share/xfce4/helpers/nfua-explorer.desktop")) or "")
      and not os.path.exists(p(A, ".local/share/xfce4/helpers/win10explorer.desktop"))
      and any("xfce4-helper-win10explorer" in f for f in os.listdir(bk)))
au = sorted(os.listdir(p(A, ".config/autostart")))
check("autostart: only the new names (fmproxy; background kept because Fast start was on)",
      au == ["nfua-explorer-background.desktop", "nfua-explorer-fmproxy.desktop"]
      and "--background" in rd(p(A, ".config/autostart/nfua-explorer-background.desktop")), au)
check("icons under the new names only (none written under an old name)", os.path.isfile(p(A, ".local/share/icons/hicolor/48x48/apps/nfua-explorer.png"))
      and not [f for dp, _d, fs in os.walk(p(A, ".local/share/icons")) for f in fs if f.startswith("win10explorer")])

F = home("f")                                     # a fresh account: no old name appears anywhere
r = run(F)
olds = [os.path.relpath(os.path.join(dp, f), F) for dp, _d, fs in os.walk(F) for f in fs
        if "win10explorer" in f and "install-backup" not in dp]
check("a fresh install creates nothing under an old name (launchers, icons, autostarts, helper)",
      r.returncode == 0 and not olds, (olds, r.stderr[-300:]))

# ---------------------------------------------------------------- a second run changes nothing
before = snapshot(A)
nbk = len(os.listdir(bk))
r = run(A)
check("a second run: no error, nothing changed, no new mimeapps backup",
      r.returncode == 0 and snapshot(A) == before and len([f for f in os.listdir(bk) if "mimeapps" in f]) == 1,
      sorted(k for k in set(before) | set(snapshot(A)) if before.get(k) != snapshot(A).get(k)))

# ---------------------------------------------------------------- B: half done earlier (new launchers there, half the rows)
B = home("b")
old_install(B)
half = MIME
for t in TYPES[:7]:
    half = half.replace("%s=%s\n" % (t, OLD), "%s=%s\n" % (t, NEW))
wr(p(B, ".config/mimeapps.list"), half)
wr(p(B, ".local/share/applications/" + NEW), rd(apps + NEW))
os.remove(p(B, ".config/autostart/win10explorer-fmproxy.desktop"))
wr(p(B, ".config/autostart/nfua-explorer-fmproxy.desktop"), "[Desktop Entry]\nExec=/x/fmproxy.py\n")
wr(p(B, ".config/autostart/nfua-explorer-background.desktop"), "[Desktop Entry]\nExec=/x/run.py --background\n")
r = run(B)
check("half-migrated: install.sh finishes it (same result as from scratch)", r.returncode == 0
      and rd(p(B, ".config/mimeapps.list")) == mi
      and sorted(os.listdir(p(B, ".config/autostart"))) == au
      and rd(p(B, ".local/share/applications/" + OLD)) == OLD_LAUNCHER, (r.stderr[-300:],))

# ---------------------------------------------------------------- C: undo, nothing changed since
r = run(A, "--undo")
o2 = entry(rd(apps + OLD))
check("--undo: the old launchers back in full (visible, old icon, window class), the new ones gone",
      r.returncode == 0 and o2.get("Icon") == "win10explorer" and "NoDisplay" not in o2
      and entry(rd(apps + OLDPC)).get("Icon") == "win10explorer-this-pc"
      and not os.path.exists(apps + NEW) and not os.path.exists(apps + NEWPC), (r.stdout[-300:], r.stderr[-300:], o2))
check("... mimeapps.list is the file from before, byte for byte", rd(p(A, ".config/mimeapps.list")) == MIME)
check("... helpers.rc FileManager=win10explorer and the old helper file back, the new one gone",
      rd(p(A, ".config/xfce4/helpers.rc")) == HELPERS_RC and os.path.isfile(p(A, ".local/share/xfce4/helpers/win10explorer.desktop"))
      and not os.path.exists(p(A, ".local/share/xfce4/helpers/nfua-explorer.desktop")))
check("... autostart under the old names only",
      sorted(os.listdir(p(A, ".config/autostart"))) == ["win10explorer-background.desktop", "win10explorer-fmproxy.desktop"])
r = run(A)
check("install again after the undo: the new ids again", r.returncode == 0 and rd(p(A, ".config/mimeapps.list")) == mi)

# ---------------------------------------------------------------- D: undo after the user changed the file
wr(p(A, ".config/mimeapps.list"), rd(p(A, ".config/mimeapps.list")).replace("video/mp4=mpv.desktop;\n", "video/mp4=mpv.desktop;\naudio/flac=mpv.desktop;\n"))
r = run(A, "--undo")
m2 = rd(p(A, ".config/mimeapps.list"))
check("--undo after a later change: the old ids written back in place, the user's new row kept",
      r.returncode == 0 and NEW not in m2 and "audio/flac=mpv.desktop;" in m2
      and all("%s=%s\n" % (t, OLD) in m2 for t in TYPES), m2)

# ---------------------------------------------------------------- E: a copy of the real file (read only)
real = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".config", "mimeapps.list")
rtext = rd(real)
if rtext is None:
    check("the real mimeapps.list is readable (skipped: none)", True)
else:
    rsum, rmt = hashlib.sha256(rtext.encode()).hexdigest(), os.stat(real).st_mtime_ns
    E = home("e")
    old_install(E, mime=rtext)
    r = run(E)
    got = rd(p(E, ".config/mimeapps.list"))
    check("a copy of the real mimeapps.list (%d lines, %d old values): mapped in place, nothing else changed"
          % (len(rtext.splitlines()), sum(rtext.count(k) for k in MAP)),
          r.returncode == 0 and got == mapped(rtext, MAP) and OLD not in got and OLDPC not in got
          and len(got.splitlines()) == len(rtext.splitlines()), (r.stderr[-300:],))
    r = run(E, "--undo")
    had_old = any(k in rtext for k in MAP)            # after the live install the real file has the new ids
    want = rtext if had_old else mapped(rtext, {v: k for k, v in MAP.items()})
    check("... and --undo gives the copy back byte for byte (%s)" % ("it had the old ids" if had_old else
          "it had the new ids already: they become the old ones"), rd(p(E, ".config/mimeapps.list")) == want)
    check("the real mimeapps.list was not touched", hashlib.sha256((rd(real) or "").encode()).hexdigest() == rsum
          and os.stat(real).st_mtime_ns == rmt)

# ---------------------------------------------------------------- the library is found by its own name only (H-31)
FAKE = os.path.join(SB, "win10common")
os.makedirs(os.path.join(FAKE, "nfua_common"))
open(os.path.join(FAKE, "nfua_common", "__init__.py"), "w").close()
env = {k: v for k, v in os.environ.items() if k not in ("NFUA_COMMON", "WIN10COMMON")}
r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import migrate; print(list(migrate._library_dirs()))"
                    % os.path.join(ROOT, "launcher")], env=dict(env, WIN10COMMON=FAKE), capture_output=True, text=True, timeout=30)
dirs = eval(r.stdout.strip() or "None")
check("migrate.py looks for the library only as NFUA_COMMON / sibling nfua-common, never the old name win10common",
      r.returncode == 0 and isinstance(dirs, list) and FAKE not in dirs
      and not [d for d in dirs if os.path.basename(d.rstrip("/")) == "win10common"], (r.stdout, r.stderr[-300:]))

shutil.rmtree(SB, ignore_errors=True)
print("%d checks, %s" % (count[0], "ALL OK" if not fails else "%d FAILED" % len(fails)), flush=True)
sys.exit(1 if fails else 0)
