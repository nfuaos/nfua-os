"""Leak gates (README section 5). The build fails on any hit; nothing is only a warning.

Gate B, the image tar:
  * a file an archive package installed and nobody changed (its md5 matches dpkg's own list) is
    the archive's content and is skipped; files of our own packages (nfua-*, python3-nfua-*) are
    always read;
  * the M3 labels: nfua-owner (dpkg owns every NFUA file), usr-local, nfua-dev, pycache (Q10),
    session, nfua-wiring, placeholder (once m1-placeholder is dropped), copyright;
  * every other file (made by a maintainer script or a hook, or changed) is read: the personal
    rules of the shared library (this machine's user, host and home, the local rules file, the
    hashed e-mail list), private keys and tokens, known non-free files by hash;
  * forbidden packages (config/packages/never.list) and paths, and the machine-identity checks.
Gate C, the ISO tree outside the squashfs: the same text checks plus the brand terms.
Allowed exceptions: config/gate-allow.txt (`LABEL PATH-GLOB  # reason`).
"""
import fnmatch
import hashlib
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tarfile

from . import config, debs, flatpakrepo, image, packages, paths

TEXT_CAP = 32 * 1024 * 1024          # text larger than this is checked as bytes only
FILE_CAP = 1024 * 1024 * 1024
SECRETS = [
    ("private-key", re.compile(rb"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----")),
    ("private-key", re.compile(rb"-----BEGIN PGP PRIVATE KEY BLOCK-----")),
    ("token", re.compile(rb"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("token", re.compile(rb"\bgithub_pat_[A-Za-z0-9_]{40,}\b")),
    ("token", re.compile(rb"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("token", re.compile(rb"\bAKIA[0-9A-Z]{16}\b")),
    ("token", re.compile(rb"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("token", re.compile(rb"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("token", re.compile(rb"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{20,}")),
]
FORBIDDEN_PATHS = [
    ("home-content", "home/?*"),
    ("ssh", "root/.ssh/*"), ("ssh", "etc/ssh/ssh_host_*"),
    ("gnupg", "root/.gnupg/*"),
    ("history", "root/.bash_history"), ("history", "home/*/.bash_history"),
    ("keyring", "*.keyring"), ("keyring", "*/keyrings/login.keyring"),
    ("network-secret", "etc/NetworkManager/system-connections/*"),
    ("git", "*/.git/*"), ("git", "*/.git"),
    ("identity", "var/lib/dbus/machine-id"), ("identity", "var/lib/systemd/random-seed"),
    ("tls-key", "etc/ssl/private/*.key"),
    # the rename's table of pre-rebrand names (nfua_common/data, a shell folder): never shipped,
    # the image holds no old names (config/repos.toml leaves it out of the library's export)
    ("legacy-names", "*legacy-names.txt"),
]
USR_MERGED = ("bin/", "sbin/", "lib/", "lib32/", "lib64/", "libx32/")

# The build machine's own tuning (README 5.6): never in the image or on the ISO. The distro's
# kernel line keeps the mitigations on; RAM-scaled defaults are written at install time by
# nfua-hwsetup into the target, so none of these files exists in the image either.
PC_TUNING_TEXT = [
    ("pc-tuning", re.compile(r"(?<![A-Za-z0-9_.-])mitigations=off(?![A-Za-z0-9_.-])")),
    ("pc-tuning", re.compile(r"nvidia-smi\s+(?:-pl|--power-limit)(?![A-Za-z0-9_-])")),
]
PC_TUNING_PATHS = [
    "etc/sysctl.d/90-desktop-tuning.conf", "etc/sysctl.d/91-zram.conf", "etc/sysctl.d/92-split-lock.conf",
    "etc/sysctl.d/93-nmi-watchdog.conf", "etc/sysctl.d/94-memory-headroom.conf",
    "etc/systemd/zram-generator.conf", "etc/X11/xorg.conf.d/20-nvidia-no-gsync.conf",
    "*gpu-power-limit*", "*power-limit*.service",
]
# NFUA code may name these settings (to detect and leave a machine's own tuning alone, or a helper
# that sets them on the user's click): the text check is for configuration, so the shipped code
# folders (apps, packaged root helpers, the library) are not read for it
PC_TUNING_CODE = ("usr/lib/nfua/*", "usr/libexec/nfua/*", "usr/lib/python3/dist-packages/nfua_common/*")
# NVIDIA driver parts (README 7): only in a variant whose lists include "nvidia". The firmware
# package linux-firmware-nvidia-graphics is not one (the free nouveau driver loads it).
NVIDIA_PACKAGE = re.compile(r"^(?:nvidia-|libnvidia-|linux-modules-nvidia-|linux-objects-nvidia-"
                            r"|linux-signatures-nvidia-|xserver-xorg-video-nvidia|nfua-os-nvidia$)")
NVIDIA_PATHS = ["usr/lib/systemd/system/nvidia*", "etc/systemd/system/nvidia*", "etc/systemd/system/*/nvidia*",
                "usr/lib/systemd/system-sleep/nvidia*", "usr/bin/nvidia-smi", "usr/bin/nvidia-settings"]
# Our own unit files / drop-ins for the NVIDIA units (any variant) must keep the GPU condition
# nfua-hwsetup writes on installed systems, and never reset it (an empty ConditionPathExists=).
NVIDIA_UNIT = "*systemd/system/nvidia*"
NVIDIA_CONDITION = re.compile(rb"^ConditionPathExists=/proc/driver/nvidia/gpus\s*$", re.M)
CONDITION_RESET = re.compile(rb"^ConditionPathExists=\s*$", re.M)
# The NVIDIA ISO's installer purges this list on computers whose live session does not drive an
# NVIDIA graphics device (hook 77, install-step gpudriver): it must name every NVIDIA package.
NVIDIA_REMOVAL = "usr/share/nfua-live/remove-nvidia.list"

# The browser's shipped defaults (README 4.1, M-16): must be in every image, valid and non-locking:
# only the policies below, every preference with "Status": "default" (the user can change it), no
# "Locked": true, the four hardware video decode preferences on.
BROWSER_POLICY = "etc/firefox/policies/policies.json"
BROWSER_POLICY_NAMES = {"Preferences", "FirefoxHome", "FirefoxSuggest"}
BROWSER_DECODE_PREFS = ("media.ffmpeg.vaapi.enabled", "media.hardware-video-decoding.force-enabled",
                        "gfx.webrender.all", "widget.dmabuf.force-enabled")
# The pre-enabled Flatpak remote (README 4.1, M-26, G-07): flatpak installed, the remote's checked
# .flatpakrepo in flatpak's static system remotes folder, and registered in /var/lib/flatpak/repo/config.
FLATPAK_REMOTES = "etc/flatpak/remotes.d"
FLATPAK_REPO_CONFIG = "var/lib/flatpak/repo/config"
# The release identity (README 4.3, M-25 / M-30, N-01): the nfua-release package's files in the image and
# its dpkg diversions of the base-files copies (so removing it brings those back), the base
# distribution's help links out of the login message, plus the NFUA OS apt channel keyring & source.
RELEASE_FILES = ("usr/lib/os-release", "etc/lsb-release", "etc/issue", "etc/issue.net", "etc/legal",
                 "etc/apt/sources.list.d/nfuaos.sources",
                 "etc/apt/preferences.d/nfuaos-pin",
                 "usr/share/keyrings/nfuaos-archive-keyring.gpg",
                 "usr/share/keyrings/nfuaos.gpg")
RELEASE_DIVERTED = ("/usr/lib/os-release", "/etc/lsb-release", "/etc/issue", "/etc/issue.net", "/etc/legal",
                    "/etc/update-motd.d/10-help-text")
RELEASE_GONE = ("etc/update-motd.d/10-help-text",)
RELEASE_FIELDS = {"NAME": "NFUA OS", "ID": "nfuaos", "ID_LIKE": "ubuntu debian", "PRETTY_NAME": "NFUA OS 26.04 Beta",
                  "VERSION_CODENAME": "resolute", "UBUNTU_CODENAME": "resolute"}
NFUA_KEYRING_REL = "usr/share/keyrings/nfuaos-archive-keyring.gpg"
NFUA_KEYRING_LINK = "usr/share/keyrings/nfuaos.gpg"
NFUA_SOURCES_REL = "etc/apt/sources.list.d/nfuaos.sources"
NFUA_PIN_REL = "etc/apt/preferences.d/nfuaos-pin"
NFUA_PIN_ALLOW = ("nfua-*", "python3-nfua-*", "python3-nfua-common", "linux-gamecapture")
_NFUA_PIN_TOKEN_RX = re.compile(r"^(?:nfua-\*|python3-nfua-\*|(?:nfua-|python3-nfua-)[a-z0-9+.-]+|linux-gamecapture)$")
LIGHTDM_PAM = "etc/pam.d/lightdm"


# M3 (plan 4.3): NFUA files must belong to a package; nothing in /usr/local; no development leftovers;
# byte code only where the packages' postinst makes it (Q10); the session wiring; the placeholder desktop
# gone once its list is dropped; a DEP-5 copyright file in every package of ours.
NFUA_TREES = ("usr/lib/nfua/", "usr/libexec/nfua/", "usr/share/nfua/", "usr/lib/python3/dist-packages/nfua_common/")
PYCACHE_OK = ("usr/lib/nfua/", "usr/lib/python3/dist-packages/nfua_common/")
PLACEHOLDER_PACKAGES = ("xfce4-panel", "xfdesktop4", "network-manager-gnome")
SESSION_FILE = "usr/share/xsessions/nfua.desktop"
SESSION_AUTOSTART = "etc/xdg/xdg-nfua/autostart/"
PLAIN_AUTOSTART = "etc/xdg/autostart/"
LIGHTDM_CONF = "etc/lightdm/lightdm.conf.d/50-nfua.conf"
WIRING = ("usr/bin/nfua-", "usr/share/applications/", SESSION_AUTOSTART, PLAIN_AUTOSTART, "usr/share/dbus-1/",
          "usr/share/polkit-1/actions/")
COMMAND_DIRS = ("usr/bin/", "usr/sbin/", "usr/libexec/", "usr/games/")
FILE_BIN = "usr/bin/file"
LIVE_REMOVE_LIST = "usr/share/nfua-live/remove-packages.list"
# the NFUA pictures (decisions 2026-11-28): the login screen / lock screen picture must be readable by the
# lightdm user; no stock desktop picture of the replaced desktop program in the image
GREETER_PICTURE = "usr/share/backgrounds/nfua/nfua-crimson-chevron-4k.jpg"
DESKTOP_PICTURE = "usr/share/backgrounds/nfua/nfua-crimson-chevron-4k.jpg"
STOCK_BACKGROUNDS = ("usr/share/backgrounds/xfce/", "usr/share/xfce4/backdrops/")


def os_release(text):
    """{key: value} of an os-release file (quotes taken off)."""
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def _pin_matches_nfua(pin):
    if not pin.startswith("release "):
        return False
    body = pin[len("release "):].strip()
    if '"' in body or "'" in body:
        return False
    fields = [f.strip() for f in body.split(",") if f.strip()]
    return any(f == "o=NFUA OS" for f in fields)


def apt_pin_problems(text):
    """[problem] of /etc/apt/preferences.d/nfuaos-pin (must deny * from NFUA OS and allow only NFUA packages)."""
    out = []
    stanzas = []
    cur = {}
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#"):
            continue
        if not line:
            if cur:
                stanzas.append(cur)
                cur = {}
            continue
        if ":" not in line:
            return ["%s has malformed line %r" % (NFUA_PIN_REL, line)]
        k, v = line.split(":", 1)
        key = k.strip().lower()
        if key in cur:
            return ["%s has duplicate %s in stanza" % (NFUA_PIN_REL, key)]
        cur[key] = v.strip()
    if cur:
        stanzas.append(cur)
    if not stanzas:
        return ["%s is empty" % NFUA_PIN_REL]
    saw_deny = False
    allowed = set()
    for st in stanzas:
        if not {"package", "pin", "pin-priority"} <= set(st):
            out.append("%s stanza missing Package/Pin/Pin-Priority" % NFUA_PIN_REL)
            continue
        if not _pin_matches_nfua(st["pin"]):
            out.append("%s stanza pin %r does not match unquoted o=NFUA OS" % (NFUA_PIN_REL, st["pin"]))
            continue
        try:
            prio = int(st["pin-priority"])
        except ValueError:
            out.append("%s has invalid Pin-Priority %r" % (NFUA_PIN_REL, st["pin-priority"]))
            continue
        pkgs = st["package"].split()
        if not pkgs:
            out.append("%s stanza has empty Package list" % NFUA_PIN_REL)
            continue
        if "*" in pkgs:
            if prio >= 0:
                out.append("%s allows Package: * at Pin-Priority %d" % (NFUA_PIN_REL, prio))
            else:
                saw_deny = True
        elif prio > 0:
            if prio > 500:
                out.append("%s Pin-Priority %d exceeds 500" % (NFUA_PIN_REL, prio))
            for tok in pkgs:
                if not _NFUA_PIN_TOKEN_RX.match(tok):
                    out.append("%s allows unexpected package pattern %r" % (NFUA_PIN_REL, tok))
                else:
                    allowed.add(tok)
    if not saw_deny:
        out.append("%s lacks negative Pin-Priority for Package: *" % NFUA_PIN_REL)
    missing = [p for p in NFUA_PIN_ALLOW if p not in allowed]
    if missing:
        out.append("%s does not allow %s" % (NFUA_PIN_REL, ", ".join(missing)))
    return out


def _valid_live_zram(text):
    """Parse zram-generator.conf INI key/values (ignoring comments) for nfua-live's default rule."""
    section = None
    kv = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].split(";", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            sec = line[1:-1].strip()
            if sec != "zram0" or section is not None:
                return False
            section = sec
            continue
        if section != "zram0" or "=" not in line:
            return False
        k, v = line.split("=", 1)
        k = k.strip().lower()
        if k in kv:
            return False
        kv[k] = v.strip()
    return (
        section == "zram0"
        and set(kv) == {"zram-size", "compression-algorithm"}
        and kv.get("zram-size") == "min(ram / 2, 4096)"
        and kv.get("compression-algorithm") == "zstd"
    )


def pam_keyring_problems(pkgs, pam_data):
    """Verify libpam-gnome-keyring is installed and /etc/pam.d/lightdm unlocks gnome-keyring."""
    out = []
    if "libpam-gnome-keyring" not in pkgs:
        out.append(("libpam-gnome-keyring", "libpam-gnome-keyring is not installed"))
    if pam_data is None:
        out.append((LIGHTDM_PAM, "missing from the image"))
        return out
    text = pam_data.decode("utf-8", "replace")
    lines = [ln.split("#", 1)[0].strip() for ln in text.splitlines() if ln.split("#", 1)[0].strip()]
    has_auth = any(re.match(r"^-?auth\b", ln) and "pam_gnome_keyring.so" in ln for ln in lines)
    has_sess = any(re.match(r"^-?session\b", ln) and "pam_gnome_keyring.so" in ln and "auto_start" in ln
                   for ln in lines)
    if not has_auth:
        out.append((LIGHTDM_PAM, "missing pam_gnome_keyring.so auth line"))
    if not has_sess:
        out.append((LIGHTDM_PAM, "missing pam_gnome_keyring.so session auto_start line"))
    return out


def release_problems(files, diversions):
    """[problem] of the release files (FILES: {path: bytes or None}) and the dpkg diversions file's text."""
    out = []
    rel = os_release((files.get("usr/lib/os-release") or b"").decode("utf-8", "replace"))
    for k, want in RELEASE_FIELDS.items():
        if rel.get(k) != want:
            out.append("os-release %s is %r, not %r" % (k, rel.get(k), want))
    for p in RELEASE_FILES[1:5]:
        data = files.get(p)
        if data is None:
            out.append("%s is missing" % p)
        elif b"NFUA OS" not in data and not (p == "etc/lsb-release" and b"DISTRIB_ID=NFUAOS" in data):
            out.append("%s does not name NFUA OS" % p)
    kr = files.get(NFUA_KEYRING_REL)
    if not kr:
        out.append("%s is missing" % NFUA_KEYRING_REL)
    if files.get(NFUA_KEYRING_LINK) is None:
        out.append("%s is missing" % NFUA_KEYRING_LINK)
    src = files.get(NFUA_SOURCES_REL)
    if src is None:
        out.append("%s is missing" % NFUA_SOURCES_REL)
    else:
        stext = src.decode("utf-8", "replace")
        if ("/" + NFUA_KEYRING_REL) not in stext and ("/" + NFUA_KEYRING_LINK) not in stext:
            out.append("%s does not reference the NFUA OS keyring" % NFUA_SOURCES_REL)
    pin = files.get(NFUA_PIN_REL)
    if pin is None:
        out.append("%s is missing" % NFUA_PIN_REL)
    else:
        out.extend(apt_pin_problems(pin.decode("utf-8", "replace")))
    for p in RELEASE_GONE:
        if files.get(p) is not None:
            out.append("%s still runs at login" % p)
    lines = diversions.splitlines()
    have = {lines[i]: lines[i + 2] for i in range(0, len(lines) - 2, 3)}
    for p in RELEASE_DIVERTED:
        if have.get(p) != "nfua-release":
            out.append("%s is not diverted by nfua-release" % p)
    return out


def flatpak_config(v=None):
    """The remote gate B expects (the selftest's fake variants carry their own)."""
    if v and "flatpak_remote" in v:
        return v["flatpak_remote"]
    return flatpakrepo.load(os.path.join(paths.CONFIG, "flatpak.toml"))


def nvidia_variant(v):
    return "nvidia" in v.get("lists", [])


def browser_policy_problems(data):
    """[problem] of the browser policy file's bytes (empty = valid and non-locking)."""
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        return ["not valid JSON: %s" % e]
    pol = doc.get("policies") if isinstance(doc, dict) else None
    if not isinstance(pol, dict) or set(doc) != {"policies"}:
        return ['the file must be {"policies": {...}} only']
    out = ["policy %s is not one of ours (it could lock or force a setting)" % k
           for k in sorted(set(pol) - BROWSER_POLICY_NAMES)]
    prefs = pol.get("Preferences")
    if not isinstance(prefs, dict):
        out.append("no Preferences policy")
        prefs = {}
    for name, val in sorted(prefs.items()):
        if not isinstance(val, dict) or val.get("Status") != "default" or "Value" not in val \
                or set(val) - {"Value", "Status", "Type"}:
            out.append('preference %s needs {"Value": ..., "Status": "default"}' % name)
    for name in BROWSER_DECODE_PREFS:
        if not (isinstance(prefs.get(name), dict) and prefs[name].get("Value") is True):
            out.append("preference %s is not on" % name)
    for k in sorted(BROWSER_POLICY_NAMES - {"Preferences"}):
        v = pol.get(k)
        if v is not None and (not isinstance(v, dict) or v.get("Locked") is not False):
            out.append('%s needs "Locked": false' % k)
    return out


class Report:
    def __init__(self, title):
        self.title = title
        self.hits = []              # (label, path, detail)
        self.counts = {"trusted": 0, "read": 0, "binary": 0}

    def hit(self, label, path, detail=""):
        self.hits.append((label, path, detail))

    @property
    def ok(self):
        return not self.hits

    def text(self, limit=60):
        out = ["%s: %s (archive files unchanged: %d, read: %d, binary: %d)" % (
            self.title, "CLEAN" if self.ok else "FAILED, %d hits" % len(self.hits),
            self.counts["trusted"], self.counts["read"], self.counts["binary"])]
        for label, path, detail in self.hits[:limit]:
            out.append("  %-14s %s  %s" % (label, path, detail))
        if len(self.hits) > limit:
            out.append("  ... %d more" % (len(self.hits) - limit))
        return "\n".join(out)


# ---- rules ---------------------------------------------------------------------------------

def library_dir(environ=None):
    """$NFUA_COMMON, the apps folder's nfua-common, else another folder next to this repo with
    nfua_common/ inside (not a -dev worktree): the same order the apps use."""
    env = environ if environ is not None else os.environ
    ok = lambda d: bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))
    if ok(env.get("NFUA_COMMON")):
        return env.get("NFUA_COMMON")
    bases = []
    for cand in (os.path.dirname(paths.REPO), env.get("NFUA_APPS_DIR"), env.get("NFUA_SHELL_ROOT")):
        if cand and cand not in bases:
            bases.append(cand)
    for b in bases:
        if ok(os.path.join(b, "nfua-common")):
            return os.path.join(b, "nfua-common")
    for b in bases:
        try:
            names = sorted(os.listdir(b))
        except OSError:
            continue
        for n in names:
            if not n.endswith("-dev") and ok(os.path.join(b, n)):
                return os.path.join(b, n)
    return None


def load_rules():
    lib = library_dir()
    if not lib:
        return None, None
    if lib not in sys.path:
        sys.path.insert(0, lib)
    from nfua_common import brand
    return brand, brand.load()


def machine_bytes():
    """The build machine's own names as byte patterns (for binary files)."""
    pw = pwd.getpwuid(os.getuid())
    import socket
    host = socket.gethostname().split(".")[0]
    out = []
    for label, val in (("home", pw.pw_dir.rstrip("/")), ("user", pw.pw_name), ("host", host)):
        if val and len(os.path.basename(val)) >= 3 and val not in ("/", "/root"):
            before = b"" if label == "home" else rb"(?<![A-Za-z0-9])"
            out.append((label, re.compile(before + re.escape(val.encode()) + rb"(?![A-Za-z0-9])")))
    return out


def allow_rules():
    out = []
    p = os.path.join(paths.CONFIG, "gate-allow.txt")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.split("#", 1)[0].split()
                if len(line) >= 2:
                    out.append((line[0], line[1]))
    return out


def _allowed(allow, label, path):
    return any(label == lab and fnmatch.fnmatch(path, glob) for lab, glob in allow)


# ---- gate B --------------------------------------------------------------------------------

def _norm(name):
    return name[2:] if name.startswith("./") else name.lstrip("/")


def _pkg_of(info_name, suffix):
    n = info_name[len("var/lib/dpkg/info/"):-len(suffix)]
    return n.split(":", 1)[0]


def dpkg_index(tar):
    """(trusted {path: md5} of archive packages, owned {path} of every package, own {path: package}
    of our own packages). Our packages' files are never trusted: gate B reads them."""
    sums, owned, own = {}, set(), {}
    with tarfile.open(tar) as t:
        for m in t:
            n = _norm(m.name)
            if not m.isreg():
                continue
            if n.startswith("var/lib/dpkg/info/") and n.endswith(".md5sums"):
                pkg = _pkg_of(n, ".md5sums")
                mine = packages.own(pkg)
                for line in t.extractfile(m).read().decode("utf-8", "replace").splitlines():
                    parts = line.split(None, 1)
                    if len(parts) == 2:
                        path = parts[1].strip()
                        if mine:
                            own[path] = pkg
                        else:
                            sums[path] = parts[0]
            elif n.startswith("var/lib/dpkg/info/") and n.endswith(".list"):
                pkg = _pkg_of(n, ".list")
                for line in t.extractfile(m).read().decode("utf-8", "replace").splitlines():
                    path = line.strip().lstrip("/")
                    if path:
                        owned.add(path)
                        if packages.own(pkg):
                            own.setdefault(path, pkg)
            elif n == "var/lib/dpkg/status":
                conf, pkg = False, ""
                for line in t.extractfile(m).read().decode("utf-8", "replace").splitlines():
                    if line.startswith("Package:"):
                        pkg = line.split(":", 1)[1].strip()
                    if line.startswith("Conffiles:"):
                        conf = True
                        continue
                    if conf and line.startswith(" "):
                        parts = line.split()
                        if len(parts) >= 2 and parts[1] != "newconffile":
                            path = parts[0].lstrip("/")
                            owned.add(path)
                            if packages.own(pkg):
                                own[path] = pkg
                            else:
                                sums[path] = parts[1]
                    else:
                        conf = False
    for d in (sums, own):
        for p in list(d):                      # merged /usr: lib/x listed, usr/lib/x stored
            if p.startswith(USR_MERGED):
                d.setdefault("usr/" + p, d[p])
    for p in list(owned):
        if p.startswith(USR_MERGED):
            owned.add("usr/" + p)
    return sums, owned, own


def dpkg_sums(tar):
    """{path: md5} of every file of an archive package (md5sums + conffiles); ours are left out."""
    return dpkg_index(tar)[0]


def check_image(v):
    rep = Report("gate B (image %s)" % v["variant"])
    tar = image.tar_path(v)
    if not os.path.isfile(tar):
        rep.hit("missing", tar, "no image tar")
        return rep
    brand, rules = load_rules()
    if rules is None:
        rep.hit("gate", "-", "the shared library (nfua_common) was not found: set NFUA_COMMON")
        return rep
    allow = allow_rules()
    mbytes = machine_bytes()
    sums, owned, own = dpkg_index(tar)
    seen, wiring = set(), {}
    nv = nvidia_variant(v)
    removal = browser = remove_live = lightdm_pam = None
    release = {p: None for p in RELEASE_FILES + RELEASE_GONE}
    diversions = ""
    fcfg = flatpak_config(v)
    remote_path = "%s/%s.flatpakrepo" % (FLATPAK_REMOTES, fcfg["name"])
    remote = None
    flatpak_cfg = None
    path_rules = FORBIDDEN_PATHS + [("pc-tuning", g) for g in PC_TUNING_PATHS]
    if not nv:
        path_rules += [("nvidia", g) for g in NVIDIA_PATHS]
    with tarfile.open(tar) as t:
        for m in t:
            n = _norm(m.name)
            seen.add(n)
            live_zram_ok = (n == "etc/systemd/zram-generator.conf" and own.get(n) == "nfua-live" and m.isreg())
            for label, glob in path_rules:
                if label == "pc-tuning" and live_zram_ok:
                    continue
                if fnmatch.fnmatch(n, glob) and not _allowed(allow, label, n):
                    rep.hit(label, n)
            if n == NFUA_KEYRING_LINK and (m.isreg() or m.issym()):
                release[n] = m.linkname.encode("utf-8", "replace") if m.issym() else b"regular"
            if not m.isreg():
                continue
            if m.size > FILE_CAP:
                rep.hit("too-large", n, "%d bytes (not read)" % m.size)
                continue
            data = t.extractfile(m).read()
            if live_zram_ok:
                ztxt = data.decode("utf-8", "replace")
                if not _valid_live_zram(ztxt):
                    if not _allowed(allow, "pc-tuning", n):
                        rep.hit("pc-tuning", n, "unexpected live zram config")
            if n == LIGHTDM_PAM:
                lightdm_pam = data
            if n == NVIDIA_REMOVAL:
                removal = set(data.decode("utf-8", "replace").split())
            if n == LIVE_REMOVE_LIST:
                remove_live = set(data.decode("utf-8", "replace").split())
            if n == BROWSER_POLICY:
                browser = data
            if n == remote_path:
                remote = data
            if n == FLATPAK_REPO_CONFIG:
                flatpak_cfg = data
            if n in release:
                release[n] = data
            if n == "var/lib/dpkg/diversions":
                diversions = data.decode("utf-8", "replace")
            if n in own and n.startswith(WIRING):
                wiring[n] = data
            if n in sums and hashlib.md5(data).hexdigest() == sums[n]:
                rep.counts["trusted"] += 1
                continue
            _scan(rep, n, data, brand, rules, mbytes, allow)
            if fnmatch.fnmatch(n, NVIDIA_UNIT) and not _allowed(allow, "nvidia-condition", n):
                if not NVIDIA_CONDITION.search(data) or CONDITION_RESET.search(data):
                    rep.hit("nvidia-condition", n, "needs ConditionPathExists=/proc/driver/nvidia/gpus, no reset")
    _identity(rep, tar, seen)
    pkgs = set(image.installed(tar))
    _m3(rep, v, tar, seen, owned, own, wiring, pkgs, allow)
    if "file" in config.package_list("base") and "m1-placeholder" not in v.get("lists", []):
        if not any(m is not None for m in (seen if FILE_BIN in seen else ())):
            if not _allowed(allow, "file-tool", FILE_BIN):
                rep.hit("file-tool", FILE_BIN, "missing from the image (M-85)")
        for pkg in sorted((remove_live or set()) & {"file", "libmagic1t64", "libmagic-mgc"}):
            if not _allowed(allow, "file-tool", LIVE_REMOVE_LIST):
                rep.hit("file-tool", LIVE_REMOVE_LIST, "%s must not be removed after install (M-85)" % pkg)
    if browser is None:
        rep.hit("browser-policy", BROWSER_POLICY, "missing from the image")
    else:
        for problem in browser_policy_problems(browser):
            rep.hit("browser-policy", BROWSER_POLICY, problem)
    for problem in release_problems(release, diversions):
        rep.hit("release", "nfua-release", problem)
    for path, detail in pam_keyring_problems(pkgs, lightdm_pam):
        if not _allowed(allow, "pam-keyring", path):
            rep.hit("pam-keyring", path, detail)
    if "flatpak" not in pkgs:
        rep.hit("flatpak-remote", "flatpak", "the flatpak package is not installed")
    if remote is None:
        rep.hit("flatpak-remote", remote_path, "missing from the image")
    else:
        for problem in flatpakrepo.problems(remote, fcfg):
            rep.hit("flatpak-remote", remote_path, problem)
    want_sec = ('[remote "%s"]' % fcfg["name"]).encode("utf-8")
    if flatpak_cfg is None or want_sec not in flatpak_cfg:
        rep.hit("flatpak-remote", FLATPAK_REPO_CONFIG, "remote %s not applied to system flatpak repo (G-07)" % fcfg["name"])
    never = set(config.package_list("never"))
    for pkg in sorted(pkgs & never):
        rep.hit("never-package", pkg)
    if not nv:
        for pkg in sorted(p for p in pkgs if NVIDIA_PACKAGE.match(p)):
            if not _allowed(allow, "nvidia", pkg):
                rep.hit("nvidia", pkg, "NVIDIA driver package outside the nvidia variant")
    else:
        for pkg in sorted(p for p in pkgs if NVIDIA_PACKAGE.match(p)):
            if pkg not in (removal or ()) and not _allowed(allow, "nvidia-removal", pkg):
                rep.hit("nvidia-removal", pkg, "missing from %s (stays on computers without NVIDIA)" % NVIDIA_REMOVAL)
    return rep


def _members(tar):
    """{path: TarInfo} of the image (the M3 rules need types and link targets)."""
    out = {}
    with tarfile.open(tar) as t:
        for m in t:
            out[_norm(m.name).rstrip("/")] = m
    return out


def _exists(p, names, members):
    """True when absolute path P is in the image (merged /usr and links inside the image followed)."""
    p = p.lstrip("/")
    for _i in range(20):
        if p.startswith(USR_MERGED):
            p = "usr/" + p
        m = members.get(p)
        if m is None:
            # a parent folder may be a link (usr-merge, alternatives)
            parts = p.split("/")
            for i in range(len(parts) - 1, 0, -1):
                pm = members.get("/".join(parts[:i]))
                if pm is not None and pm.issym():
                    base = "/".join(parts[:i - 1])
                    tgt = pm.linkname if pm.linkname.startswith("/") else os.path.normpath(
                        os.path.join("/" + base, pm.linkname))
                    p = (tgt.lstrip("/") + "/" + "/".join(parts[i:])).lstrip("/")
                    break
            else:
                return False
            continue
        if m.issym():
            base = os.path.dirname("/" + p)
            p = (m.linkname if m.linkname.startswith("/") else os.path.normpath(os.path.join(base, m.linkname))).lstrip("/")
            continue
        return True
    return False


def _command(prog, names, members):
    """True when an Exec program (absolute, or a bare name found on the system path) exists."""
    if not prog:
        return False
    if prog.startswith("/"):
        return _exists(prog, names, members)
    return any(_exists("/" + d + prog, names, members) for d in COMMAND_DIRS)


def _m3(rep, v, tar, seen, owned, own, wiring, pkgs, allow):
    """The M3 labels of plan 4.3 (README 5): ownership, /usr/local, development leftovers, byte code,
    session wiring, wiring of our commands / entries / services, placeholder packages, copyright."""
    members = _members(tar)
    live_only = set(config.package_list("live-only"))
    for n in sorted(seen):
        m = members.get(n.rstrip("/"))
        if m is None or m.isdir():
            continue
        parts = n.split("/")
        pyc = "__pycache__" in parts or n.endswith((".pyc", ".pyo"))
        if n.startswith(NFUA_TREES) and n not in owned and not (pyc and n.startswith(PYCACHE_OK)):
            if not _allowed(allow, "nfua-owner", n):
                rep.hit("nfua-owner", n, "no package owns it (a hook-copied NFUA file)")
        # base-files' postinst makes the folder layout there (empty folders, usr/local/man -> share/man)
        layout_link = m.issym() and not m.linkname.startswith("/") and ".." not in m.linkname.split("/")
        if n.startswith("usr/local/") and not layout_link and not _allowed(allow, "usr-local", n):
            rep.hit("usr-local", n)
        mine = n in own or n.startswith(NFUA_TREES)
        if mine and ("tests" in parts[:-1] or ".git" in parts or (n.endswith(".md") and not n.startswith("usr/share/doc/"))):
            if not _allowed(allow, "nfua-dev", n):
                rep.hit("nfua-dev", n, "development leftover in an NFUA package")
        if pyc and ((("nfua" in n) and not n.startswith(PYCACHE_OK)) or n in own):
            if not _allowed(allow, "pycache", n):
                rep.hit("pycache", n, "byte code only where the packages' postinst makes it (Q10)")
    # the session wiring
    for n, data in sorted(wiring.items()):
        if n.startswith(PLAIN_AUTOSTART) and n.endswith(".desktop") and own.get(n) not in live_only:
            rep.hit("session", n, "an NFUA login entry belongs in /%s (plan 2.4)" % SESSION_AUTOSTART)
    for n in sorted(seen):
        if n.startswith(SESSION_AUTOSTART) and n.endswith(".desktop") and members.get(n) is not None \
                and members[n].isreg():
            text = wiring.get(n)
            if text is None:
                with tarfile.open(tar) as t:
                    text = t.extractfile("./" + n).read()
            shows = [x for x in debs._desktop_keys(text.decode("utf-8", "replace")).get("OnlyShowIn", "").split(";") if x]
            if "XFCE" not in shows:
                rep.hit("session", n, "OnlyShowIn must name XFCE (xfce4-session starts only those)")
    if "nfua-session" in pkgs:
        with tarfile.open(tar) as t:
            def read(p):
                try:
                    return t.extractfile("./" + p).read().decode("utf-8", "replace")
                except (KeyError, AttributeError):
                    return None
            sess = read(SESSION_FILE)
            conf = read(LIGHTDM_CONF) or ""
        if sess is None:
            rep.hit("session", SESSION_FILE, "missing (nfua-session is installed)")
        else:
            names = [x for x in debs._desktop_keys(sess).get("DesktopNames", "").split(";") if x]
            if names[:1] != ["NFUA"] or "XFCE" not in names:
                rep.hit("session", SESSION_FILE, "DesktopNames must be NFUA;XFCE")
        keys = dict(l.split("=", 1) for l in conf.splitlines() if "=" in l and not l.lstrip().startswith("#"))
        # LightDM moves to the NFUA session together with the end of the placeholder desktop (wave 1):
        # until the taskbar / desktop packages exist, the NFUA session would start no panel at all
        placeholder = "m1-placeholder" in v.get("lists", [])
        if not placeholder and keys.get("user-session", "").strip() != "nfua":
            rep.hit("session", LIGHTDM_CONF, "LightDM's default session must be nfua")
        if "nfua-greeter" in pkgs and keys.get("greeter-session", "").strip() != "nfua-greeter":
            rep.hit("session", LIGHTDM_CONF, "LightDM's greeter must be nfua-greeter")
    # our commands, entries, D-Bus services and polkit files
    for n, data in sorted(wiring.items()):
        text = data.decode("utf-8", "replace") if b"\0" not in data[:8192] else ""
        bad = None
        if n.startswith("usr/bin/nfua-") and text.startswith("#!"):
            for tok in re.findall(r"(/usr/[A-Za-z0-9_./+-]+)", text):
                if tok.startswith(debs.NFUA_PREFIXES + ("/usr/bin/",)) and not _exists(tok, seen, members):
                    bad = "runs %s, which is not in the image" % tok
        elif n.endswith(".desktop"):
            prog = debs.exec_program(debs._desktop_keys(text).get("Exec", ""))
            if prog and not _command(prog, seen, members):
                bad = "Exec %s is not in the image" % prog
        elif n.startswith("usr/share/dbus-1/") and n.endswith(".service"):
            k = debs._section_keys(text, "[D-BUS Service]")
            prog = debs.exec_program(k.get("Exec", ""))
            if not _command(prog, seen, members):
                bad = "Exec %s is not in the image" % (prog or "(none)")
            elif "/system-services/" in n:
                own_rx = re.compile(r'<allow\s+own="%s"\s*/>' % re.escape(k.get("Name", "")))
                with tarfile.open(tar) as t:
                    confs = [t.extractfile("./" + c).read().decode("utf-8", "replace") for c in seen
                             if c.startswith("usr/share/dbus-1/system.d/") and members.get(c) is not None
                             and members[c].isreg()]
                if not any(own_rx.search(c) for c in confs):
                    bad = "no bus policy in /usr/share/dbus-1/system.d lets it own %s" % k.get("Name")
        elif n.startswith("usr/share/polkit-1/actions/"):
            try:
                debs.ET.fromstring(data)
            except debs.ET.ParseError as e:
                bad = "not well-formed XML: %s" % e
        if bad and not _allowed(allow, "nfua-wiring", n):
            rep.hit("nfua-wiring", n, bad)
    if "nfua-backgrounds" in pkgs:
        for pic in (GREETER_PICTURE, DESKTOP_PICTURE):
            m = members.get(pic)
            if m is None or not m.isreg():
                rep.hit("backgrounds", pic, "missing (nfua-backgrounds is installed)")
                continue
            if not m.mode & 0o004:
                rep.hit("backgrounds", pic, "not readable by other users (the lightdm user shows it)")
            parts = pic.split("/")
            for i in range(1, len(parts)):
                d = members.get("/".join(parts[:i]))
                if d is not None and d.isdir() and not d.mode & 0o001:
                    rep.hit("backgrounds", "/".join(parts[:i]), "folder not searchable by other users")
    for n in sorted(seen):
        if n.startswith(STOCK_BACKGROUNDS) and members.get(n) is not None and members[n].isreg() \
                and not _allowed(allow, "backgrounds", n):
            rep.hit("backgrounds", n, "a stock desktop picture (the NFUA desktop has its own)")
    if "m1-placeholder" not in v.get("lists", []):
        for pkg in PLACEHOLDER_PACKAGES:
            if pkg in pkgs and not _allowed(allow, "placeholder", pkg):
                rep.hit("placeholder", pkg, "the stock Xfce placeholder is still installed")
    with tarfile.open(tar) as t:
        for pkg in sorted(p for p in pkgs if packages.own(p)):
            path = "usr/share/doc/%s/copyright" % pkg
            try:
                data = t.extractfile("./" + path).read()
            except (KeyError, AttributeError):
                data = None
            if data is None or not data.startswith(debs.DEP5.encode()):
                if not _allowed(allow, "copyright", pkg):
                    rep.hit("copyright", path, "missing or not a DEP-5 file")


def _scan(rep, path, data, brand, rules, mbytes, allow):
    sha = hashlib.sha256(data).hexdigest()
    if sha in rules.sha256 and not _allowed(allow, "known-file", path):
        rep.hit("known-file", path, rules.sha256[sha])
    for label, rx in SECRETS:
        if rx.search(data) and not _allowed(allow, label, path):
            rep.hit(label, path)
    if b"\0" in data[:8192] or len(data) > TEXT_CAP:
        rep.counts["binary"] += 1
        for label, rx in mbytes:
            if rx.search(data) and not _allowed(allow, label, path):
                rep.hit(label, path, "(bytes)")
        return
    rep.counts["read"] += 1
    text = data.decode("utf-8", "replace")
    for label, found in brand.personal_in(text, rules):
        if not _allowed(allow, label, path):
            rep.hit(label, path, found)
    code = any(fnmatch.fnmatch(path, g) for g in PC_TUNING_CODE)
    for label, rx in PC_TUNING_TEXT:
        m = None if code else rx.search(text)
        if m and not _allowed(allow, label, path):
            rep.hit(label, path, m.group(0))


def _identity(rep, tar, seen):
    with tarfile.open(tar) as t:
        def read(p):
            try:
                return t.extractfile("./" + p).read()
            except (KeyError, AttributeError):
                return None
        mid = read("etc/machine-id")
        if mid is None or mid.strip():
            rep.hit("identity", "etc/machine-id", "must exist and be empty")
        host = read("etc/hostname")
        if host is None or host.strip() != b"nfua-os":
            rep.hit("identity", "etc/hostname", repr(host))


# ---- gate C --------------------------------------------------------------------------------

def check_squashfs(path, rep=None, unsquashfs_cmd=None):
    """Verify the squashfs root entry is `drwxr-xr-x root/root` (G-01)."""
    from . import runner
    if unsquashfs_cmd is None:
        if os.path.isdir(runner.tree_dir()):
            cmd = runner.tool("unsquashfs", "-lls", path)
        else:
            exe = shutil.which("unsquashfs")
            if not exe:
                raise runner.BuildError("unsquashfs not found for squashfs root check")
            cmd = [exe, "-lls", path]
    else:
        cmd = list(unsquashfs_cmd) + ["-lls", path]
    p = subprocess.run(cmd, capture_output=True, text=True, env=runner.clean_env(), stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        msg = "unsquashfs -lls failed (exit %d): %s" % (p.returncode, (p.stderr or p.stdout).strip())
        if rep is not None:
            rep.hit("squashfs-root", path, msg)
        return [msg]
    first = next((ln.strip() for ln in p.stdout.splitlines() if ln.strip()), "")
    parts = first.split()
    if len(parts) < 2 or parts[0] != "drwxr-xr-x" or parts[1] != "root/root":
        msg = "squashfs root entry is %r, expected drwxr-xr-x root/root (G-01)" % first
        if rep is not None:
            rep.hit("squashfs-root", path, msg)
        return [msg]
    return []


def check_iso(v):
    rep = Report("gate C (ISO tree %s)" % v["variant"])
    root = paths.sub(v["variant"], "iso")
    brand, rules = load_rules()
    if rules is None:
        rep.hit("gate", "-", "the shared library (nfua_common) was not found: set NFUA_COMMON")
        return rep
    allow = allow_rules()
    mbytes = machine_bytes()
    for d, dirs, files in os.walk(root):
        for n in files:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, root)
            if rel == "casper/filesystem.squashfs":
                check_squashfs(p, rep=rep)
                continue                      # gate B checked its content
            with open(p, "rb") as f:
                data = f.read()
            _scan(rep, rel, data, brand, rules, mbytes, allow)
            if b"\0" not in data[:8192]:
                for term, part in brand.terms_in(data.decode("utf-8", "replace"), rules):
                    if not _allowed(allow, "brand", rel):
                        rep.hit("brand", rel, part)
    nv = nvidia_variant(v)
    lic_path = os.path.join(root, "NVIDIA-LICENSE.txt")
    if nv:
        if not os.path.isfile(lic_path):
            rep.hit("nvidia-license", "NVIDIA-LICENSE.txt", "missing from nvidia ISO")
        else:
            with open(lic_path, encoding="utf-8", errors="replace") as f:
                lic_text = f.read()
            if not lic_text.strip() or "1.1" not in lic_text or "NVIDIA Corporation" not in lic_text:
                rep.hit("nvidia-license", "NVIDIA-LICENSE.txt", "incomplete NVIDIA license text")
    elif os.path.lexists(lic_path):
        rep.hit("nvidia-license", "NVIDIA-LICENSE.txt", "must not be present on standard ISO")
    return rep


# ---- self-check: the gate must catch planted fakes -----------------------------------------

def fake_flatpakrepo(url="https://repo.example.invalid/repo/", seed=b"selftest"):
    """(bytes of a .flatpakrepo file, its key's fingerprint) with a made-up version 4 RSA public key
    packet (never a real key: the selftest and the unit tests)."""
    import base64
    n = hashlib.sha512(seed).digest() * 4                    # a 2048-bit "modulus"
    body = b"\x04" + (1700000000).to_bytes(4, "big") + b"\x01" + (len(n) * 8).to_bytes(2, "big") + n \
        + (17).to_bytes(2, "big") + b"\x01\x00\x01"
    pkt = b"\x99" + len(body).to_bytes(2, "big") + body
    fpr = hashlib.sha1(pkt[:3] + body).hexdigest().upper()
    text = ("[Flatpak Repo]\nTitle=Selftest\nUrl=%s\nHomepage=https://example.invalid/\n"
            "Comment=Made-up remote\nGPGKey=%s\n" % (url, base64.b64encode(pkt).decode()))
    return text.encode(), fpr


def selftest():
    """Build small fake image tars under build/selftest and check that gate B stops each planted
    leak and passes the clean one. Returns (ok, lines)."""
    import io
    import pwd as _pwd
    import socket
    import time as _time
    base = paths.sub("selftest")
    from . import runner
    runner.remove_tree(base)
    os.makedirs(base)
    user = _pwd.getpwuid(os.getuid()).pw_name
    host = socket.gethostname().split(".")[0]
    home = _pwd.getpwuid(os.getuid()).pw_dir
    trusted = b"archive file\n"
    status = (b"Package: base-files\nStatus: install ok installed\nVersion: 1\n"
              b"Conffiles:\n /etc/issue " + hashlib.md5(b"Ubuntu\n").hexdigest().encode() + b"\n\n"
              b"Package: flatpak\nStatus: install ok installed\nVersion: 1\n\n"
              b"Package: libpam-gnome-keyring\nStatus: install ok installed\nVersion: 1\n\n")
    repo_url = "https://repo.example.invalid/repo/"
    remote, remote_fpr = fake_flatpakrepo(repo_url)
    other_key, _x = fake_flatpakrepo(repo_url, seed=b"another key")
    fcfg = {"name": "selftest", "from": repo_url + "selftest.flatpakrepo", "url": repo_url, "fingerprint": remote_fpr}
    remote_path = FLATPAK_REMOTES + "/selftest.flatpakrepo"
    with open(os.path.join(paths.CONFIG, "files", "common", BROWSER_POLICY), "rb") as f:
        policy = f.read()
    rel_dir = os.path.join(paths.REPO, "debs", "nfua-release")
    key_dir = os.path.join(paths.REPO, "debs", "nfua-keyring")

    def rel_file(p, base=rel_dir):
        with open(os.path.join(base, p), "rb") as f:
            return f.read()
    diversions = "".join("%s\n/usr/lib/nfua-release/base-files%s\nnfua-release\n" % (p, p)
                         for p in RELEASE_DIVERTED).encode()
    common = {
        BROWSER_POLICY: policy,
        remote_path: remote,
        FLATPAK_REPO_CONFIG: b'[core]\nrepo_version=1\n\n[remote "selftest"]\nurl=' + repo_url.encode() + b"\n",
        "usr/lib/os-release": rel_file("usr/lib/os-release"),
        "etc/lsb-release": rel_file("usr/share/nfua-release/etc/lsb-release"),
        "etc/issue.net": rel_file("usr/share/nfua-release/etc/issue.net"),
        "etc/legal": rel_file("usr/share/nfua-release/etc/legal"),
        NFUA_SOURCES_REL: rel_file("usr/share/nfua-release/etc/apt/sources.list.d/nfuaos.sources"),
        NFUA_PIN_REL: rel_file("usr/share/nfua-release/etc/apt/preferences.d/nfuaos-pin"),
        NFUA_KEYRING_REL: rel_file(NFUA_KEYRING_REL, base=key_dir),
        NFUA_KEYRING_LINK: ("link", "nfuaos-archive-keyring.gpg"),
        "var/lib/dpkg/diversions": diversions,
        "etc/machine-id": b"",
        "etc/hostname": b"nfua-os\n",
        "etc/issue": rel_file("usr/share/nfua-release/etc/issue"),
        "usr/share/doc/base-files/README": trusted,
        "var/lib/dpkg/status": status,
        LIGHTDM_PAM: b"-auth optional pam_gnome_keyring.so\n-session optional pam_gnome_keyring.so auto_start\n",
        "usr/bin/file": b"\0ELF file\0",
        "var/lib/dpkg/info/base-files.md5sums":
            hashlib.md5(trusted).hexdigest().encode() + b"  usr/share/doc/base-files/README\n",
    }
    key = b"-----BEGIN OPENSSH " + b"PRIVATE KEY-----\nAAAA\n-----END OPENSSH PRIVATE KEY-----\n"
    NV_PKG = b"Package: nvidia-driver-595-open\nStatus: install ok installed\nVersion: 1\n\n"
    FW_PKG = b"Package: linux-firmware-nvidia-graphics\nStatus: install ok installed\nVersion: 1\n\n"
    NV_COND = b"ConditionPathExists=/proc/driver/nvidia/gpus\n"
    cases = [
        ("clean", {}, None),
        ("user name in a generated file", {"etc/motd": ("made by %s\n" % user).encode()}, "user"),
        ("host name", {"etc/hostname": ("%s\n" % host).encode()}, "host"),
        ("home path in a binary", {"usr/lib/x.so": b"\0ELF\0" + home.encode() + b"/x\0"}, "home"),
        ("private key", {"etc/x/id": key}, "private-key"),
        ("changed archive file", {"usr/share/doc/base-files/README": ("by %s\n" % user).encode()}, "user"),
        ("file in /home", {"home/jdoe/notes.txt": b"hi\n"}, "home-content"),
        ("machine id kept", {"etc/machine-id": b"0123456789abcdef0123456789abcdef\n"}, "identity"),
        ("pre-rebrand name table",
         {"usr/lib/python3/dist-packages/nfua_common/data/legacy-names.txt": b"config nfua/shell old\n"},
         "legacy-names"),
        # this PC's own tuning (README 5.6)
        ("mitigations off on the kernel line",
         {"etc/default/grub": b'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash mitigations=off"\n'}, "pc-tuning"),
        ("mitigations off in a grub.d file",
         {"etc/default/grub.d/60-x.cfg": b'GRUB_CMDLINE_LINUX="$GRUB_CMDLINE_LINUX mitigations=off"\n'}, "pc-tuning"),
        ("PC sysctl tuning file", {"etc/sysctl.d/94-memory-headroom.conf": b"vm.min_free_kbytes=1\n"}, "pc-tuning"),
        ("PC zram size", {"etc/systemd/zram-generator.conf": b"[zram0]\nzram-size=16384\n"}, "pc-tuning"),
        ("GPU power limit setter",
         {"etc/systemd/system/gpu-power-limit.service": b"[Service]\nExecStart=/usr/bin/true\n"}, "pc-tuning"),
        ("power limit command",
         {"etc/rc.local": b"nvidia-smi -pl 240\n"}, "pc-tuning"),
        ("a packaged root helper naming the setting is fine",
         {"usr/libexec/nfua/nfua-demo-gpu-helper": b"CMD = ['nvidia-smi', '-pl', str(watts)]  # nvidia-smi -pl\n",
          "var/lib/dpkg/info/nfua-demo.list": b"/usr/libexec/nfua/nfua-demo-gpu-helper\n"}, None),
        ("code naming the setting is fine",
         {"usr/lib/nfua/nfua-hwsetup/x.py": b"OWN = 'mitigations=off'\n",
          "var/lib/dpkg/info/nfua-hwsetup.list": b"/usr/lib/nfua/nfua-hwsetup/x.py\n"}, None),
        # NVIDIA parts only in the nvidia variant (README 7)
        ("NVIDIA package in the standard image",
         {"var/lib/dpkg/status": status + NV_PKG}, "nvidia"),
        ("NVIDIA unit in the standard image",
         {"usr/lib/systemd/system/nvidia-suspend.service": b"[Unit]\n"}, "nvidia"),
        ("NVIDIA firmware is not a driver",
         {"var/lib/dpkg/status": status + FW_PKG}, None),
        ("NVIDIA package in the nvidia image",
         {"var/lib/dpkg/status": status + NV_PKG, NVIDIA_REMOVAL: b"nvidia-driver-595-open\n"}, None, ["nvidia"]),
        ("NVIDIA image without its removal list", {"var/lib/dpkg/status": status + NV_PKG}, "nvidia-removal", ["nvidia"]),
        ("NVIDIA package missing from the list",
         {"var/lib/dpkg/status": status + NV_PKG, NVIDIA_REMOVAL: b"libnvidia-gl-595\n"}, "nvidia-removal", ["nvidia"]),
        ("unconditional NVIDIA drop-in",
         {"etc/systemd/system/nvidia-persistenced.service.d/10-x.conf": b"[Service]\nNice=1\n"},
         "nvidia-condition", ["nvidia"]),
        ("NVIDIA drop-in resetting the condition",
         {"etc/systemd/system/nvidia-suspend.service.d/90-x.conf": b"[Unit]\nConditionPathExists=\n" + NV_COND},
         "nvidia-condition", ["nvidia"]),
        ("NVIDIA drop-in with the condition",
         {"etc/systemd/system/nvidia-suspend.service.d/50-x.conf": b"[Unit]\n" + NV_COND}, None, ["nvidia"]),
        # the browser's defaults (README 4.1): in the image, valid, non-locking
        ("browser policy missing", {BROWSER_POLICY: None}, "browser-policy"),
        ("browser policy not JSON", {BROWSER_POLICY: policy[:-8]}, "browser-policy"),
        ("browser preference locked",
         {BROWSER_POLICY: policy.replace(b'"Status": "default"', b'"Status": "locked"', 1)}, "browser-policy"),
        ("browser home page locked",
         {BROWSER_POLICY: policy.replace(b'"Locked": false', b'"Locked": true', 1)}, "browser-policy"),
        # the release identity (README 4.3, M-25 / M-30)
        ("base distribution's os-release",
         {"usr/lib/os-release": b'NAME="Base"\nID=base\nID_LIKE=debian\n'}, "release"),
        ("base distribution's login line", {"etc/issue": b"Base 26.04 \\n \\l\n"}, "release"),
        ("help links still in the login message",
         {"etc/update-motd.d/10-help-text": b"#!/bin/sh\nprintf 'help'\n"}, "release"),
        ("release files not diverted", {"var/lib/dpkg/diversions": b""}, "release"),
        ("NFUA OS keyring missing", {NFUA_KEYRING_REL: None}, "release"),
        ("NFUA OS sources missing", {NFUA_SOURCES_REL: None}, "release"),
        ("NFUA OS apt pin missing", {NFUA_PIN_REL: None}, "release"),
        ("NFUA OS apt pin weak",
         {NFUA_PIN_REL: b"Package: nfua-* python3-nfua-common linux-gamecapture\nPin: release o=NFUA OS\nPin-Priority: 500\n"},
         "release"),
        ("NFUA OS apt pin quoted origin",
         {NFUA_PIN_REL: b'Package: *\nPin: release o="NFUA OS"\nPin-Priority: -1\n\n'
                        b'Package: nfua-* python3-nfua-common linux-gamecapture\nPin: release o="NFUA OS"\nPin-Priority: 500\n'},
         "release"),
        # the pre-enabled Flatpak remote (README 4.1, M-26, G-07)
        ("flatpak remote missing", {remote_path: None}, "flatpak-remote"),
        ("flatpak remote not applied to repo config", {FLATPAK_REPO_CONFIG: b"[core]\nrepo_version=1\n"}, "flatpak-remote"),
        ("flatpak not installed", {"var/lib/dpkg/status": status.split(b"Package: flatpak")[0]}, "flatpak-remote"),
        ("flatpak remote with another key", {remote_path: other_key}, "flatpak-remote"),
        ("flatpak remote elsewhere",
         {remote_path: remote.replace(repo_url.encode(), b"https://elsewhere.example.invalid/repo/")}, "flatpak-remote"),
        ("flatpak remote with a filter",
         {remote_path: remote + b"Filter=/etc/x\n"}, "flatpak-remote"),
        ("libpam-gnome-keyring missing",
         {"var/lib/dpkg/status": status.replace(b"libpam-gnome-keyring", b"other-pkg")}, "pam-keyring"),
        ("lightdm PAM missing gnome-keyring auth",
         {LIGHTDM_PAM: b"-session optional pam_gnome_keyring.so auto_start\n"}, "pam-keyring"),
        ("lightdm PAM missing gnome-keyring auto_start",
         {LIGHTDM_PAM: b"-auth optional pam_gnome_keyring.so\n-session optional pam_gnome_keyring.so\n"}, "pam-keyring"),
    ]
    # M3 (plan 4.3): a fake package of ours = its files + dpkg's .list / .md5sums + a status stanza
    dep5 = (debs.DEP5 + "\nUpstream-Name: x\n\nFiles: *\nCopyright: none\nLicense: Unlicense\n").encode()

    def own_pkg(name, files, copyright_file=True):
        files = dict(files)
        if copyright_file:
            files["usr/share/doc/%s/copyright" % name] = dep5
        out = dict(files)
        out["var/lib/dpkg/info/%s.list" % name] = "".join("/%s\n" % f for f in sorted(files)).encode()
        out["var/lib/dpkg/info/%s.md5sums" % name] = "".join(
            "%s  %s\n" % (hashlib.md5(d).hexdigest(), f) for f, d in sorted(files.items())).encode()
        return out, ("Package: %s\nStatus: install ok installed\nVersion: 1\n\n" % name).encode()

    def with_pkgs(*specs, extra_status=b""):
        out, st = {}, status
        for name, files, *rest in specs:
            f, stanza = own_pkg(name, files, *(rest or [True]))
            out.update(f)
            st += stanza
        out["var/lib/dpkg/status"] = st + extra_status
        return out
    wrapper = b"#!/bin/sh\nexec /usr/bin/python3 /usr/lib/nfua/nfua-demo/run.py \"$@\"\n"
    app = {"usr/lib/nfua/nfua-demo/run.py": b"print('demo')\n", "usr/bin/nfua-demo": wrapper,
           "usr/bin/python3": b"\0ELF python\0"}
    entry = b"[Desktop Entry]\nType=Application\nName=Demo\nExec=nfua-demo --start\nOnlyShowIn=XFCE;\n"
    cases += [
        ("NFUA package, wired and owned", with_pkgs(("nfua-demo", app)), None),
        ("hook-copied NFUA file", {"usr/lib/nfua/nfua-demo/run.py": b"print('demo')\n"}, "nfua-owner"),
        ("own package files are read",
         with_pkgs(("nfua-demo", dict(app, **{"usr/lib/nfua/nfua-demo/who.txt": ("by %s\n" % user).encode()}))), "user"),
        ("file in /usr/local", {"usr/local/bin/tool": b"#!/bin/sh\n"}, "usr-local"),
        ("link out of /usr/local", {"usr/local/bin/tool": ("link", "/usr/lib/nfua/nfua-demo/run.py")}, "usr-local"),
        ("the base layout link in /usr/local", {"usr/local/man": ("link", "share/man")}, None),
        ("tests in an NFUA package",
         with_pkgs(("nfua-demo", dict(app, **{"usr/lib/nfua/nfua-demo/tests/t.py": b"x\n"}))), "nfua-dev"),
        ("repo doc in an NFUA package",
         with_pkgs(("nfua-demo", dict(app, **{"usr/lib/nfua/nfua-demo/README.md": b"x\n"}))), "nfua-dev"),
        ("byte code made by postinst (Q10)",
         dict(with_pkgs(("nfua-demo", app)), **{"usr/lib/nfua/nfua-demo/__pycache__/run.cpython-314.pyc": b"\0pyc"}), None),
        ("byte code elsewhere", {"usr/libexec/nfua-live/__pycache__/x.cpython-314.pyc": b"\0pyc"}, "pycache"),
        ("login entry in the plain autostart folder",
         with_pkgs(("nfua-demo", dict(app, **{"etc/xdg/autostart/nfua-demo.desktop": entry}))), "session"),
        ("live-only login entry in the plain autostart folder",
         with_pkgs(("nfua-live", {"etc/xdg/autostart/nfua-live-session.desktop":
                                  b"[Desktop Entry]\nType=Application\nName=L\nExec=/usr/bin/python3\n",
                                  "usr/bin/python3": b"\0ELF python\0"})), None),
        ("session login entry without XFCE",
         with_pkgs(("nfua-demo", dict(app, **{"etc/xdg/xdg-nfua/autostart/nfua-demo.desktop":
                                             entry.replace(b"OnlyShowIn=XFCE;", b"OnlyShowIn=NFUA;")}))), "session"),
        ("session login entry with XFCE",
         with_pkgs(("nfua-demo", dict(app, **{"etc/xdg/xdg-nfua/autostart/nfua-demo.desktop": entry}))), None),
        ("session package without its session file", with_pkgs(("nfua-session", {})), "session"),
        ("session file, LightDM on the stock session while the placeholder is listed",
         dict(with_pkgs(("nfua-session", {SESSION_FILE: b"[Desktop Entry]\nName=NFUA OS\nExec=startxfce4\n"
                                                         b"Type=Application\nDesktopNames=NFUA;XFCE\n",
                                          "usr/bin/startxfce4": b"#!/bin/sh\n"})),
              **{LIGHTDM_CONF: b"[Seat:*]\nuser-session=xfce\n"}), None, ["base", "m1-placeholder"]),
        ("session file with the wrong desktop names",
         with_pkgs(("nfua-session", {SESSION_FILE: b"[Desktop Entry]\nName=NFUA OS\nExec=startxfce4\n"
                                                    b"Type=Application\nDesktopNames=XFCE\n",
                                     "usr/bin/startxfce4": b"#!/bin/sh\n"})), "session"),
        ("session file, LightDM still on the stock session",
         with_pkgs(("nfua-session", {SESSION_FILE: b"[Desktop Entry]\nName=NFUA OS\nExec=startxfce4\nType=Application\n"
                                                    b"DesktopNames=NFUA;XFCE\n"})), "session"),
        ("session wired",
         dict(with_pkgs(("nfua-session", {SESSION_FILE: b"[Desktop Entry]\nName=NFUA OS\nExec=startxfce4\n"
                                                         b"Type=Application\nDesktopNames=NFUA;XFCE\n",
                                          "usr/bin/startxfce4": b"#!/bin/sh\n"})),
              **{LIGHTDM_CONF: b"[Seat:*]\nuser-session=nfua\n"}), None),
        ("wrapper without its program",
         with_pkgs(("nfua-demo", {k: d for k, d in app.items() if not k.endswith("run.py")})), "nfua-wiring"),
        ("menu entry without its program",
         with_pkgs(("nfua-demo", dict(app, **{"usr/share/applications/nfua-demo.desktop":
                                             entry.replace(b"Exec=nfua-demo", b"Exec=nfua-gone")}))), "nfua-wiring"),
        ("system service without a bus policy",
         with_pkgs(("nfua-demo", dict(app, **{
             "usr/share/dbus-1/system-services/io.github.nfuaos.Demo1.service":
                 b"[D-BUS Service]\nName=io.github.nfuaos.Demo1\nExec=/usr/bin/python3 -I /usr/libexec/nfua/demo\nUser=root\n",
             "usr/libexec/nfua/demo": b"x\n"}))), "nfua-wiring"),
        ("broken polkit file",
         with_pkgs(("nfua-demo", dict(app, **{"usr/share/polkit-1/actions/io.github.nfuaos.demo.policy": b"<policyconfig>"}))),
         "nfua-wiring"),
        ("placeholder desktop after its list is dropped",
         {"var/lib/dpkg/status": status + b"Package: xfce4-panel\nStatus: install ok installed\nVersion: 1\n\n"},
         "placeholder", ["base", "nfua"]),
        ("placeholder package is never-listed too (M3)",
         {"var/lib/dpkg/status": status + b"Package: xfce4-panel\nStatus: install ok installed\nVersion: 1\n\n"},
         "never-package", ["base", "m1-placeholder"]),
        ("own package without a copyright file", with_pkgs(("nfua-demo", app, False)), "copyright"),
        ("NFUA pictures in place", with_pkgs(("nfua-backgrounds", {GREETER_PICTURE: b"\xff\xd8jpeg", DESKTOP_PICTURE: b"\xff\xd8jpeg"})), None),
        ("login picture missing", with_pkgs(("nfua-backgrounds", {})), "backgrounds"),
        ("login picture not readable by the lightdm user",
         dict(with_pkgs(("nfua-backgrounds", {DESKTOP_PICTURE: b"\xff\xd8jpeg"})), **{GREETER_PICTURE: ("mode", 0o600, b"\xff\xd8jpeg")}),
         "backgrounds"),
        ("stock desktop picture", {"usr/share/backgrounds/xfce/xfce-shapes.svg": b"<svg/>"}, "backgrounds"),
        ("file binary missing (M-85)", {FILE_BIN: None}, "file-tool"),
        ("file marked for live removal (M-85)", {LIVE_REMOVE_LIST: b"calamares\nfile\n"}, "file-tool"),
        ("NVIDIA metapackage in the standard image", with_pkgs(("nfua-os-nvidia", {})), "nvidia"),
        ("NVIDIA metapackage missing from the removal list",
         dict(with_pkgs(("nfua-os-nvidia", {})), **{NVIDIA_REMOVAL: b"nvidia-driver-595-open\n"}),
         "nvidia-removal", ["nvidia"]),
        ("NVIDIA metapackage in the nvidia image",
         dict(with_pkgs(("nfua-os-nvidia", {})), **{NVIDIA_REMOVAL: b"nfua-os-nvidia\n"}),
         None, ["nvidia"]),
        ("live zram config in nfua-live",
         with_pkgs(("nfua-live", {"etc/systemd/zram-generator.conf":
                                  b"[zram0]\nzram-size = min(ram / 2, 4096)\ncompression-algorithm = zstd\n"})),
         None),
        ("PC zram size disguised inside nfua-live",
         with_pkgs(("nfua-live", {"etc/systemd/zram-generator.conf": b"[zram0]\nzram-size=16384\n"})),
         "pc-tuning"),
    ]
    lines, ok = [], True
    for case in cases:
        title, plant, want = case[:3]
        files = dict(common)
        files.update(plant)
        files = {k: d for k, d in files.items() if d is not None}     # None = the file is not there
        v = {"variant": "selftest/" + str(len(lines)), "lists": case[3] if len(case) > 3 else ["base"],
             "flatpak_remote": fcfg}
        os.makedirs(paths.sub(v["variant"]), exist_ok=True)
        with tarfile.open(image.tar_path(v), "w") as t:
            for n in sorted(files):
                ti = tarfile.TarInfo("./" + n)
                ti.mtime = int(_time.time())
                if isinstance(files[n], tuple) and files[n][0] == "link":       # ("link", target)
                    ti.type, ti.linkname = tarfile.SYMTYPE, files[n][1]
                    t.addfile(ti)
                    continue
                if isinstance(files[n], tuple):                                 # ("mode", mode, bytes)
                    ti.mode, data = files[n][1], files[n][2]
                    ti.size = len(data)
                    t.addfile(ti, io.BytesIO(data))
                    continue
                ti.size = len(files[n])
                t.addfile(ti, io.BytesIO(files[n]))
        rep = check_image(v)
        labels = {h[0] for h in rep.hits}
        good = (rep.ok if want is None else want in labels)
        ok = ok and good
        lines.append("%s %-32s %s" % ("ok  " if good else "FAIL", title,
                                      "clean" if rep.ok else ", ".join(sorted(labels))))
    runner.remove_tree(base)
    return ok, lines
