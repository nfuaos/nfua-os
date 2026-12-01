"""Finding the game's program among the files a setup made: the .exe files that are new since the
setup started (in game/ and in the prefix's drive C, the system folder left out), ranked; the
user confirms the choice. Uninstallers, redistributables, crash reporters, updaters and the like
are left out."""
import math
import os
import re

from .. import pe

SKIP = re.compile(
    r"(^|[\W_])(unins\d*|uninst\w*|uninstall\w*|setup|install(er)?|vc_?redist\w*|vcredist\w*|dxsetup|dxwebsetup|"
    r"directx\w*|dotnet\w*|ndp\d+\w*|physx\w*|oalinst|crash\w*|bugreport\w*|\w*reporter|errorreport\w*|"
    r"ue\d?prereq\w*|prereq\w*|easyanticheat_setup|eac_?setup|\w*updater|update|autoupdate\w*|launcherpatcher|"
    r"patcher|cefsharp\w*|cefprocess|\w*crashhandler\w*|crashpad\w*|unitycrashhandler\w*|awesomium\w*|"
    r"python\w*|7z\w*|dxdiag|vc_?runtime\w*|steamworks|steam_?setup|gog_?galaxy\w*|goggalaxy\w*|"
    r"notification_helper|helper)([\W_]|$)", re.I)
SKIP_DIRS = re.compile(r"(^|/)(_commonredist|redist|redistributables?|directx|dotnet|vcredist|support|"
                       r"__installer|installers?|prereq\w*|_?crashreport\w*|tools/crash\w*)(/|$)", re.I)
LESSER = re.compile(r"(launcher|config\w*|settings|editor|server|benchmark|tool\w*|sdk|mod_?manager|"
                    r"dedicated|test)", re.I)
DRIVE_C_SKIP = ("windows", "programdata", "users/public", "users/steamuser/appdata/local/temp")


def _exes(root, depth=8, skip_system=False):
    out = set()
    if not root or not os.path.isdir(root):
        return out
    base = root.rstrip(os.sep).count(os.sep)
    for dirpath, dirs, files in os.walk(root):
        rel = os.path.relpath(dirpath, root).replace(os.sep, "/").lower()
        if skip_system and any(rel == s or rel.startswith(s + "/") for s in DRIVE_C_SKIP):
            dirs[:] = []
            continue
        if dirpath.count(os.sep) - base >= depth:
            dirs[:] = []
        for f in files:
            if f.lower().endswith(".exe"):
                out.add(os.path.join(dirpath, f))
    return out


def snapshot(game_dir, prefix):
    """The .exe files there now (before the setup runs)."""
    drive_c = os.path.join(prefix, "pfx", "drive_c") if prefix else ""
    return _exes(game_dir) | _exes(drive_c, skip_system=True)


def _words(text):
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 1 and w not in ("the", "of", "and")}


def score(path, name, roots=()):
    """(score, facts) of one candidate; higher = more likely the game."""
    base = os.path.basename(path)
    stem = os.path.splitext(base)[0]
    rel = path
    for r in roots:
        if r and (path + os.sep).startswith(r.rstrip(os.sep) + os.sep):
            rel = os.path.relpath(path, r)
            break
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    facts = {"path": path, "rel": rel, "size": size, "arch": None, "gui": None, "product": "", "icon": False}
    try:
        p = pe.PE(path)
        facts["arch"] = p.arch
        facts["gui"] = p.subsystem == 2
        info = pe.version_info(p)
        facts["product"] = info.get("ProductName") or info.get("FileDescription") or ""
        facts["icon"] = bool(pe.icons(p))
    except (pe.NotPE, OSError, ValueError):
        return -100.0, facts
    s = math.log10(max(size, 1000))                        # 3 (1 KB) .. 9 (1 GB)
    want = _words(name)
    have = _words(stem) | _words(facts["product"])
    if want:
        s += 4.0 * len(want & have) / len(want)
    if stem.lower().replace(" ", "") == name.lower().replace(" ", ""):
        s += 2
    if facts["gui"]:
        s += 1.5
    else:
        s -= 2
    if facts["icon"]:
        s += 1
    if LESSER.search(stem):
        s -= 2.5
    if re.search(r"-win(64|32)-shipping$", stem, re.I):
        s += 1.5                                           # Unreal's real game program
    if os.path.isdir(os.path.join(os.path.dirname(path), stem + "_Data")):
        s += 2                                             # Unity: <Name>.exe next to <Name>_Data
    s -= 0.4 * rel.count(os.sep)
    return round(s, 3), facts


def candidates(before, game_dir, prefix, name, limit=5):
    """[facts with "score"] of the new programs, best first (at most limit)."""
    after = snapshot(game_dir, prefix)
    new = sorted(after - set(before)) or sorted(after)
    drive_c = os.path.join(prefix, "pfx", "drive_c") if prefix else ""
    out = []
    for path in new:
        rel_dir = os.path.dirname(path)
        for r in (game_dir, drive_c):
            if r and (path + os.sep).startswith(r.rstrip(os.sep) + os.sep):
                rel_dir = os.path.dirname(os.path.relpath(path, r))
                break
        rel_dir = rel_dir.replace(os.sep, "/")
        if SKIP.search(os.path.splitext(os.path.basename(path))[0]) or SKIP_DIRS.search(rel_dir):
            continue
        sc, facts = score(path, name, (game_dir, drive_c))
        if sc <= -100:
            continue
        facts["score"] = sc
        out.append(facts)
    out.sort(key=lambda f: (-f["score"], f["path"]))
    return out[:limit]
