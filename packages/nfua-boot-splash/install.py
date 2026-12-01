#!/usr/bin/env python3
"""NFUA boot screen (nfua-boot-splash): installs the Plymouth theme "nfua" on this computer.

The theme folder (/usr/share/plymouth/themes/nfua) is put together from three folders of this repo, each with
its own licence: theme/nfua/ (nfua.plymouth + nfua.script, NFUA code, The Unlicense), artwork/ (the NFUA logo,
CC0 1.0: boot-logo_200.png / boot-logo_270.png become logo-200.png / logo-270.png) and theme/spinner/ (the
NFUA OS spinner and password-prompt artwork, CC0 1.0: its SOURCE.txt).

    python3 install.py --check                    the theme is sound (no root, changes nothing)
    python3 install.py --system --dry-run         every step it would take (no root, changes nothing)
    python3 install.py --system                   run AS USER: it asks sudo itself for each step:
                                                    the current /usr/share/plymouth/themes/nfua (if any)
                                                    and the default.plymouth choice are saved to
                                                    /var/backups/nfua-boot-splash/<time>/, the theme is
                                                    replaced as a whole, made the default.plymouth
                                                    alternative, and the boot image is rebuilt
                                                    (update-initramfs -u, about a minute)
    python3 install.py --system --undo [--dry-run]  puts the saved theme and choice back (the newest
                                                    backup) and rebuilds the boot image
    python3 install.py --system --status          JSON: installed / older / not installed, the default
    python3 install.py --system --destdir DIR     the package nfua-boot-splash (NFUA OS image, contract K1): the
                                                    theme under DIR/usr/share/plymouth/themes/nfua, nothing else
                                                    (no sudo, no home folder; the package's postinst offers it as a
                                                    default.plymouth choice, the image build sets it)

Refuses under sudo (euid 0), from an automation session (an automation session may only use --check, --dry-run
and --status) and inside a test harness or with a HOME that is not the account's own (the real system
is never changed there). On a system where the package nfua-boot-splash owns the theme folder (NFUA OS),
--system and --system --undo refuse: dpkg keeps that folder. Tests: $NFUA_BOOT_SPLASH_ROOT = a fake root: every file goes below it, every
command is written to <fake root>/var/log/nfua-boot-splash/commands.log instead of being run (the
alternative's link in the fake root is set as update-alternatives would), sudo is never called.
"""
import hashlib
import json
import os
import pwd
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
PARTS = os.path.join(HERE, "theme", "nfua")             # nfua.plymouth + nfua.script (NFUA code)
SPINNER = os.path.join(HERE, "theme", "spinner")        # NFUA spinner & password-prompt artwork (CC0 1.0)
ARTWORK = os.path.join(HERE, "artwork")                 # the NFUA logo (CC0 1.0)
LOGOS = {"logo-200.png": "boot-logo_200.png", "logo-270.png": "boot-logo_270.png"}
SRC = None      # a ready theme folder to use instead of the parts (tests); None = put together from the parts
THEMES = "/usr/share/plymouth/themes"
DST = THEMES + "/nfua"
STAGE = THEMES + "/.nfua-new"
PLYMOUTH_FILE = DST + "/nfua.plymouth"
ALT_LINK = THEMES + "/default.plymouth"
ALT_NAME = "default.plymouth"
ALT_STATE = "/etc/alternatives/default.plymouth"
ALT_PRIORITY = "120"
BACKUP_DIR = "/var/backups/nfua-boot-splash"
COMMAND_LOG = "/var/log/nfua-boot-splash/commands.log"        # fake root only
MAX_FILE = 2000000
PNG_SIG = b"\x89PNG\r\n\x1a\n"
PACKAGE_LIST = "/var/lib/dpkg/info/nfua-boot-splash.list"   # the package owns the theme folder
HARNESS_KEYS = ("NFUA_HARNESS", "NFUA_COMMON_RESTART_TEST", "NFUA_COMMON_INSTALL_FENCE", "NFUA_HIDDEN_DISPLAY",
                "NFUA_TEST_NO_ROOT")
USAGE = "usage: install.py --check | --system [--dry-run | --undo [--dry-run] | --status] | --system --destdir DIR"


class Refused(Exception):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


# ------------------------------------------------------------------------------ the theme folder
def theme_sources():
    """{installed name: the repo file it is a copy of}: theme/nfua/*, the two logo sizes from artwork/ and the
    pictures of theme/spinner/ (its SOURCE.* notes stay in the repo). Raises OSError when a part is missing."""
    out = {}
    for n in sorted(os.listdir(PARTS)):
        out[n] = os.path.join(PARTS, n)
    for n in sorted(os.listdir(SPINNER)):
        if not n.startswith("SOURCE."):
            if n in out:
                raise OSError("theme/spinner/%s: the same name as a theme/nfua file" % n)
            out[n] = os.path.join(SPINNER, n)
    for n, art in sorted(LOGOS.items()):
        p = os.path.join(ARTWORK, art)
        if not os.path.isfile(p):
            raise OSError("artwork/%s is missing" % art)
        if n in out:
            raise OSError("%s: the logo name is taken by another part" % n)
        out[n] = p
    return out


def assemble(dest):
    """Put the theme together in DEST (a new folder): byte copies of theme_sources(); links are refused (a
    link in a part would otherwise be followed)."""
    os.makedirs(dest)
    for n, p in theme_sources().items():
        if os.path.islink(p) or not os.path.isfile(p):
            raise OSError("%s: not a regular file" % os.path.relpath(p, HERE))
        shutil.copyfile(p, os.path.join(dest, n))
    return dest


class theme_folder:
    """`with theme_folder() as d:` the theme to check / install: SRC (tests) or a fresh, private copy put
    together from the parts (removed afterwards). A part that is missing gives a folder without it, so
    check_theme names what is missing."""

    def __init__(self, src=None):
        self.src, self.tmp = src or SRC, None

    def __enter__(self):
        if self.src:
            return self.src
        self.tmp = tempfile.mkdtemp(prefix="nfua-boot-splash-theme-")
        d = os.path.join(self.tmp, "nfua")
        try:
            assemble(d)
        except OSError as e:
            self.problem = str(e)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, ".assembly-problem"), "w") as f:
                f.write(str(e))
        return d

    def __exit__(self, *_a):
        if self.tmp:
            shutil.rmtree(self.tmp, ignore_errors=True)
        return False


def theme_files(src):
    return sorted(n for n in os.listdir(src) if n != ".assembly-problem")


def referenced_images(script_text):
    """The picture names the script loads: every Image("name.png") literal, the logo sizes the size rule
    can pick (logo-<N>.png for each `return N;` in nfua_logo_source) and the spinner frames."""
    import re
    names = set(re.findall(r'Image\("([^"]+)"\)', script_text))
    m = re.search(r"fun nfua_logo_source \(size\)\s*\{(.*?)\n\}", script_text, re.S)
    for n in re.findall(r"return (\d+);", m.group(1) if m else ""):
        names.add("logo-%s.png" % n)
    m = re.search(r"^THROBBER_FRAMES = (\d+);", script_text, re.M)
    for i in range(1, int(m.group(1)) + 1 if m else 1):
        names.add("throbber-%04d.png" % i)
    return names


def check_theme(src=None):
    """[problems] of the theme (SRC / SRC argument, else put together from the parts): only regular files,
    nfua.plymouth (module script, the paths this installer uses), nfua.script, PNG pictures (signature,
    size); every picture the script loads is there and every picture there is used."""
    if not (src or SRC):
        with theme_folder() as d:
            return check_theme(d)
    src = src or SRC
    bad = []
    if os.path.isfile(os.path.join(src, ".assembly-problem")):
        with open(os.path.join(src, ".assembly-problem")) as f:
            bad.append("the theme could not be put together: " + f.read())
    if not os.path.isdir(src) or os.path.islink(src):
        return ["the theme folder %s is missing" % src]
    names = theme_files(src)
    for n in names:
        p = os.path.join(src, n)
        if os.path.islink(p) or not os.path.isfile(p):
            bad.append("%s: not a regular file" % n)
            continue
        if os.path.getsize(p) >= MAX_FILE:
            bad.append("%s: too big" % n)
        if n.endswith(".png"):
            with open(p, "rb") as f:
                if f.read(8) != PNG_SIG:
                    bad.append("%s: not a PNG" % n)
        elif n not in ("nfua.plymouth", "nfua.script"):
            bad.append("%s: unexpected file" % n)
    try:
        with open(os.path.join(src, "nfua.plymouth")) as f:
            ply = f.read().splitlines()
    except OSError:
        return bad + ["nfua.plymouth is missing"]
    for want in ("ModuleName=script", "ImageDir=" + DST, "ScriptFile=" + DST + "/nfua.script"):
        if want not in ply:
            bad.append("nfua.plymouth: no line %s" % want)
    try:
        with open(os.path.join(src, "nfua.script")) as f:
            script = f.read()
    except OSError:
        return bad + ["nfua.script is missing"]
    used = referenced_images(script)
    pngs = {n for n in names if n.endswith(".png")}
    for n in sorted(used - pngs):
        bad.append("the script loads %s, which is not in the theme" % n)
    for n in sorted(pngs - used):
        bad.append("%s is in the theme but the script never loads it" % n)
    return bad


# ------------------------------------------------------------------------------ where it may run
def fake_root(env=None):
    env = os.environ if env is None else env
    return env.get("NFUA_BOOT_SPLASH_ROOT", "")


def real_home(env):
    try:
        own = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        return False
    return os.path.realpath(env.get("HOME") or "/nonexistent") == own


def _add_common_path(env=None):
    env = os.environ if env is None else env
    for d in (env.get("NFUA_COMMON"), os.path.join(os.path.dirname(HERE), "nfua-common")):
        if d and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py")):
            if d not in sys.path:
                sys.path.insert(1, d)
            break


def _import_automation(env=None):
    _add_common_path(env)
    from nfua_common import automation
    return automation


def agent_ancestor_problem(proc="/proc", pid=None, max_depth=128, env=None):
    """Walk /proc/<pid>/environ from parent up to pid 1 before invoking sudo.
    Unreadable parents owned by another uid (e.g. root-owned lightdm) are skipped when euid != 0;
    invalid pid/ppid <= 0, cycles, depth >= max_depth, or own-uid unreadable parents fail closed."""
    try:
        automation = _import_automation(env)
        bprefixes = tuple(p.encode() for p in automation.prefixes())
    except ImportError:
        return "nfua_common.automation is unavailable: refusing (fail closed)"
    pid = os.getppid() if pid is None else pid
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return "invalid parent pid %r (failing closed)" % (pid,)
    uid = os.geteuid()
    seen = set()
    while pid > 1:
        if pid in seen or len(seen) >= max_depth:
            return "parent chain loops or exceeds %d levels (failing closed)" % max_depth
        seen.add(pid)
        base = os.path.join(proc, str(pid))
        try:
            with open(os.path.join(base, "environ"), "rb") as f:
                keys = [e.split(b"=", 1)[0] for e in f.read().split(b"\0") if e]
            hit = next((k.decode(errors="replace") for k in keys if k.startswith(bprefixes)), None)
            if hit:
                try:
                    with open(os.path.join(base, "comm")) as f:
                        name = f.read().strip()
                except OSError:
                    name = "?"
                return "parent %d (%s) has %s" % (pid, name, hit)
        except OSError as e:
            if uid == 0:
                return "cannot read %s/environ (%s): refusing (failing closed)" % (base, e.strerror or e)
            try:
                st_uid = os.stat(base).st_uid
            except OSError:
                return "cannot inspect parent %d (%s): refusing (failing closed)" % (pid, e.strerror or e)
            if st_uid == uid:
                return "cannot read %s/environ (%s): refusing (failing closed)" % (base, e.strerror or e)
        try:
            with open(os.path.join(base, "stat"), "rb") as f:
                stat = f.read()
            ppid = int(stat[stat.rindex(b")") + 2:].split()[1])
        except (OSError, ValueError, IndexError) as e:
            return "cannot read parent of pid %d (%s): refusing (failing closed)" % (
                pid, getattr(e, "strerror", None) or type(e).__name__)
        if ppid <= 0:
            return "invalid parent pid %d for pid %d (failing closed)" % (ppid, pid)
        pid = ppid
    return None


def automation_problem(env):
    """The library's session gate (nfua_common.automation.session_problem), failing closed when
    nfua_common.automation is unavailable."""
    try:
        automation = _import_automation(env)
        return automation.session_problem(env)
    except ImportError:
        return "nfua_common.automation is unavailable: refusing (fail closed)"


def refusal(fake, dry, env=None, euid=None):
    """Why the real system must not be changed now, or None. A dry run and a fake root never touch it."""
    env = os.environ if env is None else env
    if fake:
        if not os.path.isabs(fake) or os.path.realpath(fake) == "/":
            return "install.py: $NFUA_BOOT_SPLASH_ROOT must be an absolute test folder, not /"
        return None
    if dry:
        return None
    if (os.geteuid() if euid is None else euid) == 0:
        return ("install.py --system: run it as your own user, not with sudo: it asks sudo itself for each "
                "step")
    try:
        automation = _import_automation(env)
    except ImportError:
        return "install.py --system: nfua_common.automation is unavailable: refusing (fail closed)"
    if automation.in_environ(env):
        return ("install.py --system: started from an automation session: run it yourself (an automation "
                "session may only use --check, --dry-run and --status)")
    why = automation_problem(env)
    if why:
        return "install.py --system: " + why
    if any(env.get(k) for k in HARNESS_KEYS) or not real_home(env):
        return ("install.py --system: inside a test harness or with a HOME that is not your own the real "
                "system is never changed (use $NFUA_BOOT_SPLASH_ROOT)")
    why = agent_ancestor_problem(env=env)
    if why:
        return "install.py --system: started from an automation session (%s): run it yourself" % why
    return None


class Root:
    """Every root step. Fake root: below it, commands logged. Real: one sudo call each, after the guard."""

    def __init__(self, fake="", dry=False, out=print, env=None):
        self.fake, self.dry, self.out = fake, dry, out
        self.env = os.environ if env is None else env

    def R(self, path):
        return self.fake + path if self.fake else path

    def _guard(self):
        why = refusal(self.fake, False, self.env)
        if why:
            raise Refused(why)

    def say(self, text):
        self.out("  %s%s" % ("would " if self.dry else "", text))

    def sudo(self, argv, data=None):
        """One root command (real: sudo; fake: logged, with update-alternatives --set / --remove played
        on the fake link so status and undo can be tested)."""
        shown = argv if len(argv) < 12 else argv[:7] + ["<%d files of the checked copy>" % (len(argv) - 8), argv[-1]]
        self.say("run: " + " ".join(shown))
        if self.dry:
            return True
        self._guard()
        if self.fake:
            p = self.R(COMMAND_LOG)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "a") as f:
                f.write(" ".join(argv) + "\n")
            return self._fake(argv, data)
        quiet = subprocess.DEVNULL if argv[0] == "tee" else None       # tee repeats its input
        return subprocess.run(["sudo"] + list(argv), input=data, stdout=quiet).returncode == 0

    def _fake(self, argv, data):
        cmd = argv[0]
        if cmd == "update-alternatives" and argv[1] == "--set":
            link = self.R(ALT_STATE)
            os.makedirs(os.path.dirname(link), exist_ok=True)
            if os.path.lexists(link):
                os.unlink(link)
            os.symlink(argv[3], link)
        elif cmd == "update-alternatives" and argv[1] == "--remove":
            link = self.R(ALT_STATE)
            if os.path.islink(link) and os.readlink(link) == argv[3]:
                os.unlink(link)
        elif cmd == "install" and argv[1] == "-d":
            os.makedirs(self.R(argv[-1]), mode=int(argv[argv.index("-m") + 1], 8), exist_ok=True)
        elif cmd == "install":
            dest = self.R(argv[-1])
            for src in argv[argv.index("0644") + 1:-1]:
                shutil.copyfile(src, os.path.join(dest, os.path.basename(src)))
                os.chmod(os.path.join(dest, os.path.basename(src)), 0o644)
        elif cmd == "tee":
            with open(self.R(argv[1]), "wb") as f:
                f.write(data or b"")
        elif cmd == "tar" and argv[1] == "-cpf":
            with tarfile.open(self.R(argv[2]), "w") as t:
                t.add(self.R(argv[4]) + "/" + argv[5], arcname=argv[5])
        elif cmd == "tar" and argv[1] == "-xpf":
            with tarfile.open(self.R(argv[2])) as t:
                t.extractall(self.R(argv[4]), filter="data")
        elif cmd == "rm":
            target = self.R(argv[-1])
            if os.path.isdir(target) and not os.path.islink(target):
                shutil.rmtree(target)
            elif os.path.lexists(target):
                os.unlink(target)
        elif cmd == "mv":
            os.replace(self.R(argv[-2]), self.R(argv[-1]))
        return True

    # reads (no root needed: the theme folder, the alternative link and the backups' list are readable)
    def exists(self, path):
        return os.path.lexists(self.R(path))

    def readlink(self, path):
        try:
            return os.readlink(self.R(path))
        except OSError:
            return None

    def read(self, path):
        try:
            with open(self.R(path), "rb") as f:
                return f.read()
        except OSError:
            return None

    def listdir(self, path):
        try:
            return sorted(os.listdir(self.R(path)))
        except OSError:
            return None


# ------------------------------------------------------------------------------ state
def latest_backup(root):
    """The backup folder BACKUP_DIR/latest names, or "" when there is none or it is not sound: one line,
    an absolute path already in normal form (no "..", no "//", no trailing "/"), a folder directly below
    BACKUP_DIR (not a link, not anywhere else), and it exists."""
    data = root.read(BACKUP_DIR + "/latest")
    if not data:
        return ""
    try:
        bk = data.decode("utf-8").strip()
    except UnicodeDecodeError:
        return ""
    if not bk or "\n" in bk or "\0" in bk or os.path.normpath(bk) != bk or os.path.dirname(bk) != BACKUP_DIR:
        return ""
    name = os.path.basename(bk)
    if name in ("", ".", "..", "latest") or name.startswith("."):
        return ""
    real = root.R(bk)
    if os.path.islink(real) or not os.path.isdir(real):
        return ""
    if os.path.dirname(os.path.realpath(real)) != os.path.realpath(root.R(BACKUP_DIR)):
        return ""
    return bk


def installed_state(root, src=None):
    """(state, details): "installed" (byte-equal to the repo's theme), "older" (another version of the
    theme), "not installed"."""
    if not (src or SRC):
        with theme_folder() as d:
            return installed_state(root, d)
    src = src or SRC
    have = root.listdir(DST)
    if have is None:
        return "not installed", {}
    want = theme_files(src)
    diff = sorted(set(have) ^ set(want))
    for n in sorted(set(have) & set(want)):
        with open(os.path.join(src, n), "rb") as f:
            if root.read(DST + "/" + n) != f.read():
                diff.append(n)
    return ("installed" if not diff else "older"), {"different": diff[:20], "count": len(diff)}


def status(env=None):
    root = Root(fake_root(env), True, lambda *_a: None, env)
    st, det = installed_state(root)
    latest = latest_backup(root)
    return {"theme": st, "differences": det.get("count", 0), "default": root.readlink(ALT_STATE),
            "default_is_nfua": root.readlink(ALT_STATE) == PLYMOUTH_FILE,
            "latest_backup": latest or None, "source": SRC or HERE,
            "packaged": root.exists(PACKAGE_LIST),
            "check": check_theme() or "ok"}


# ------------------------------------------------------------------------------ actions
def install(dry=False, out=print, env=None):
    env = os.environ if env is None else env
    fake = fake_root(env)
    bad = check_theme()
    if bad:
        out("install.py --system: the theme folder %s is not sound; nothing changed:" % SRC)
        for b in bad:
            out("  " + b)
        return 1
    why = refusal(fake, dry, env)
    if why:
        out(why)
        return 2
    root = Root(fake, dry, out, env)
    if root.exists(PACKAGE_LIST):
        out(PACKAGED_MSG)
        return 2
    st, det = installed_state(root)
    alt = root.readlink(ALT_STATE)
    out("Theme: %s (%s)%s; default boot screen now: %s" % (
        DST, st, "" if st != "older" else ", %d file(s) differ" % det["count"], alt or "none"))
    if st == "installed" and alt == PLYMOUTH_FILE:
        out("Nothing to do: the NFUA boot screen is installed and is the default.")
        return 0
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bk, n = "%s/%s" % (BACKUP_DIR, stamp), 1
    while root.exists(bk):                      # two runs in one second: never write into an older backup
        n += 1
        bk = "%s/%s-%d" % (BACKUP_DIR, stamp, n)
    out("\n%s%s:" % ("Installing" + (" (dry run: nothing changes)" if dry else ""),
                     " into %s" % fake if fake else " (sudo)"))
    tmp = tempfile.mkdtemp(prefix="nfua-boot-splash-")
    try:
        # a private copy of the checked theme: what is installed is what was checked
        stage = os.path.join(tmp, "nfua")
        if SRC:
            shutil.copytree(SRC, stage, symlinks=True)
        else:
            assemble(stage)
        if check_theme(stage):
            out("install.py --system: the theme changed while it was copied; nothing changed")
            return 1
        files = [os.path.join(stage, n) for n in theme_files(stage)]
        state = {"time": stamp, "default_before": alt, "theme_before": st != "not installed"}
        # readable (755 / 644): the saved theme is public, and --undo / --status read the state as the user
        steps = [(["install", "-d", "-m", "755", bk], None)]
        if st != "not installed":
            steps.append((["tar", "-cpf", bk + "/theme.tar", "-C", THEMES, "nfua"], None))
        steps.append((["tee", bk + "/state.json"], (json.dumps(state, indent=1) + "\n").encode()))
        # noted as the newest backup at once, before the old theme is deleted: a run that stops (or a
        # computer that goes off) after this point still leaves --undo the backup it needs
        steps.append((["tee", BACKUP_DIR + "/latest"], (bk + "\n").encode()))
        steps += [
            (["rm", "-rf", "--", STAGE], None),
            (["install", "-d", "-o", "root", "-g", "root", "-m", "755", STAGE], None),
            (["install", "-o", "root", "-g", "root", "-m", "0644"] + files + [STAGE], None),
            (["rm", "-rf", "--", DST], None),
            (["mv", "-T", STAGE, DST], None),
            (["update-alternatives", "--install", ALT_LINK, ALT_NAME, PLYMOUTH_FILE, ALT_PRIORITY], None),
            (["update-alternatives", "--set", ALT_NAME, PLYMOUTH_FILE], None),
            (["update-initramfs", "-u"], None),
        ]
        for argv, data in steps:
            if not root.sudo(argv, data):
                out("install.py --system: the step `%s` failed; stopped. Undo: python3 install.py --system --undo"
                    % " ".join(argv[:3]))
                return 1
    except Refused as e:
        out(str(e))
        return 2
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    out("Done%s. The NFUA boot screen shows at the next start. Undo: python3 install.py --system --undo"
        % (" (dry run: nothing changed)" if dry else ""))
    return 0


def undo(dry=False, out=print, env=None):
    env = os.environ if env is None else env
    fake = fake_root(env)
    root = Root(fake, dry, out, env)
    bk = latest_backup(root)
    if root.exists(BACKUP_DIR + "/latest") and not bk:
        out("install.py --system --undo: %s/latest does not name a backup folder directly below %s; nothing "
            "changed" % (BACKUP_DIR, BACKUP_DIR))
        return 1
    if root.exists(PACKAGE_LIST):
        out(PACKAGED_MSG)
        return 2
    state = root.read(bk + "/state.json") if bk else None
    if not state:
        out("install.py --system --undo: no backup of this installer under %s (nothing was installed by it, or "
            "it was undone already); nothing changed" % BACKUP_DIR)
        return 0
    why = refusal(fake, dry, env)
    if why:
        out(why)
        return 2
    try:
        state = json.loads(state)
    except ValueError:
        out("install.py --system --undo: %s/state.json is unreadable; nothing changed" % bk)
        return 1
    before = state.get("default_before")
    out("Putting back the boot screen from %s (default then: %s)%s:" % (bk, before or "none",
                                                                       " (dry run: nothing changes)" if dry else ""))
    steps = [(["rm", "-rf", "--", STAGE], None),        # a half-made copy of a run that stopped
             (["rm", "-rf", "--", DST], None)]
    if state.get("theme_before"):
        steps.append((["tar", "-xpf", bk + "/theme.tar", "-C", THEMES, "nfua"], None))
    if before and before != PLYMOUTH_FILE:
        steps.append((["update-alternatives", "--set", ALT_NAME, before], None))
    if not state.get("theme_before"):
        steps.append((["update-alternatives", "--remove", ALT_NAME, PLYMOUTH_FILE], None))
    elif before == PLYMOUTH_FILE:
        steps.append((["update-alternatives", "--set", ALT_NAME, PLYMOUTH_FILE], None))
    steps += [(["mv", "-T", BACKUP_DIR + "/latest", bk + "/undone"], None),
              (["update-initramfs", "-u"], None)]
    try:
        for argv, data in steps:
            if not root.sudo(argv, data):
                out("install.py --system --undo: the step `%s` failed; stopped" % " ".join(argv[:3]))
                return 1
    except Refused as e:
        out(str(e))
        return 2
    out("Done%s. The earlier boot screen shows at the next start." % (" (dry run: nothing changed)" if dry else ""))
    return 0


PACKAGED_MSG = ("install.py --system: the package nfua-boot-splash owns %s here (%s): dpkg keeps it; nothing "
                "changed (remove the package first to manage the theme with this installer)" % (DST, PACKAGE_LIST))


# ------------------------------------------------------------------------------ the package (contract K1)
def stage_package(destdir):
    """install.py --system --destdir DIR: the theme as the package nfua-boot-splash ships it (the same files,
    0644, under DIR/usr/share/plymouth/themes/nfua). Exit 0, or 1 (the theme is not sound: nothing staged)."""
    _add_common_path()
    from nfua_common import installer
    st = installer.Stage("nfua-boot-splash", destdir, here=HERE)
    bad = check_theme()
    if bad:
        print("install.py --system --destdir: the theme is not sound; nothing staged:", file=sys.stderr)
        for b in bad:
            print("  " + b, file=sys.stderr)
        return 1
    with theme_folder() as d:
        for n in theme_files(d):
            st.file("%s/%s" % (DST, n), os.path.join(d, n), 0o644)
    print("staged %d files of the theme under %s%s" % (len(st.files), st.destdir, DST))
    return 0


def main(argv, env=None, out=print):
    args = list(argv)
    if "--system" in args and any(a == "--destdir" or a.startswith("--destdir=") for a in args):
        rest = [a for a in args if a != "--system"]
        dest = rest[1] if len(rest) == 2 and rest[0] == "--destdir" else (
            rest[0].split("=", 1)[1] if len(rest) == 1 and rest[0].startswith("--destdir=") else "")
        if not dest or len(set(args)) != len(args):
            print("usage: install.py --system --destdir DIR", file=sys.stderr)
            return 2
        return stage_package(dest)
    if args == ["--check"]:
        bad = check_theme()
        for b in bad:
            out(b)
        out("theme %s: %s" % (SRC or "theme/nfua + artwork + theme/spinner", "not sound" if bad else "ok"))
        return 1 if bad else 0
    if not args or args[0] != "--system" or len(set(args)) != len(args):
        print(USAGE, file=sys.stderr)
        return 2
    opts = set(args[1:])
    if not opts <= {"--dry-run", "--undo", "--status"} or ("--status" in opts and len(opts) > 1):
        print(USAGE, file=sys.stderr)
        return 2
    if "--status" in opts:
        out(json.dumps(status(env), indent=1))
        return 0
    if "--undo" in opts:
        return undo("--dry-run" in opts, out, env)
    return install("--dry-run" in opts, out, env)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
