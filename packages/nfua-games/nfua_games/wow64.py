"""32-bit games in Proton and the overlay: the distribution ships MangoHud for 64-bit programs only
(no 32-bit Vulkan layer), so a 32-bit game in Proton gets no overlay. Proton's WoW64 mode
(`PROTON_USE_WOW64=1`: the 32-bit game runs inside a 64-bit process) lets the 64-bit MangoHud
load. Per game: "auto" (on when the game is 32-bit, the overlay is wanted, no 32-bit MangoHud is
installed and the game's Proton knows the switch), "on", "off". A PROTON_USE_WOW64 the user set
(environment or Steam's launch options) always wins.
"""
import glob
import json
import os
import re
import shlex
import struct

from . import local

I386, AMD64 = 0x14C, 0x8664


def pe_arch(path):
    """"32-bit" / "64-bit" / None for a PE program file (reads its header only)."""
    try:
        with open(path, "rb") as f:
            head = f.read(64)
            if len(head) < 64 or head[:2] != b"MZ":
                return None
            off, = struct.unpack_from("<I", head, 0x3C)
            if off > 64 * 1024 * 1024:
                return None
            f.seek(off)
            pe = f.read(6)
    except OSError:
        return None
    if len(pe) < 6 or pe[:4] != b"PE\0\0":
        return None
    machine, = struct.unpack_from("<H", pe, 4)
    return {I386: "32-bit", AMD64: "64-bit"}.get(machine)


EXE_IN_TEXT = re.compile(r'''["']?((?:\$\{?DIR\}?|\$HOME|~|/)?[^"'\s]*?\.exe)\b''', re.I)


def main_exe(game, exes_from_steam=None):
    """The game's own program: Steam's launch entry, the program a launcher starts, the one chosen
    in the Game Library, else the biggest .exe at the top of the folder."""
    folder = game.get("folder") or ""
    for rel in exes_from_steam or []:
        p = os.path.join(folder, rel.replace("\\", "/"))
        if os.path.isfile(p):
            return p
    if game.get("exe") and os.path.isfile(game["exe"]):
        return game["exe"]
    text = local._read_text(game["launcher"]) if game.get("launcher") else ""
    base = folder or os.path.dirname(game.get("launcher") or "")
    m = re.search(r"^GAME_EXE=", text, re.M)        # the Game Library's own launch.sh: GAME_EXE="$DIR"/'quoted'
    if m:
        lex = shlex.shlex(text[m.end():], posix=True)
        lex.whitespace_split, lex.commenters = True, ""
        try:
            word = lex.get_token() or ""
        except ValueError:
            word = ""
        cand = re.sub(r"^\$\{?DIR\}?/", "", word)
        p = cand if os.path.isabs(cand) else os.path.join(base, cand)
        if cand and os.path.isfile(p):
            return p
    for m in EXE_IN_TEXT.finditer("\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))):
        cand = m.group(1)
        cand = re.sub(r"^\$\{?DIR\}?/?", "", cand)
        cand = cand.replace("$HOME", os.path.expanduser("~")).replace("~", os.path.expanduser("~"), 1)
        p = cand if os.path.isabs(cand) else os.path.join(folder or os.path.dirname(game.get("launcher") or ""), cand)
        if os.path.isfile(p):
            return p
    if folder and os.path.isdir(folder):
        exes = [p for p in glob.glob(os.path.join(folder, "*.exe")) + glob.glob(os.path.join(folder, "*.EXE"))
                if not local.EXE_SKIP.search(os.path.basename(p))]
        if exes:
            return max(exes, key=lambda p: os.path.getsize(p))
    return None


def layer_dirs():
    given = os.environ.get("NFUA_GAMES_VULKAN_LAYER_DIRS")
    if given is not None:
        return [d for d in given.split(os.pathsep) if d]
    home = os.path.expanduser("~")
    return ["/usr/share/vulkan/implicit_layer.d", "/etc/vulkan/implicit_layer.d",
            "/usr/local/share/vulkan/implicit_layer.d", os.path.join(home, ".local/share/vulkan/implicit_layer.d")]


def mangohud_32bit():
    """True when a 32-bit MangoHud Vulkan layer is installed (then nothing needs WoW64)."""
    for d in layer_dirs():
        for f in glob.glob(os.path.join(d, "*.json")):
            name = os.path.basename(f).lower()
            if "mangohud" not in name:
                continue
            if re.search(r"(x86|i386|i686|32)\.json$", name) and "x86_64" not in name:
                return True
            try:
                with open(f, encoding="utf-8") as fh:
                    lib = json.load(fh).get("layer", {}).get("library_path", "")
            except (OSError, ValueError, AttributeError):
                continue
            if re.search(r"i386|i686|lib32|/lib/mangohud", lib):
                return True
    return False


def proton_knows(proton_folder):
    """The Proton build reads PROTON_USE_WOW64 (its `proton` script names it)."""
    if not proton_folder:
        return False
    try:
        with open(os.path.join(proton_folder, "proton"), encoding="utf-8", errors="replace") as f:
            return "PROTON_USE_WOW64" in f.read(4 * 1024 * 1024)
    except OSError:
        return False


def decide(game, prof, env_now, proton_folder):
    """(set it: bool, why: plain words) for this start."""
    choice = prof.get("wow64", "auto")
    if game.get("arch") != "32-bit":
        return False, ""
    if "PROTON_USE_WOW64" in env_now or "PROTON_USE_WOW64" in (game.get("launch_options") or ""):
        return False, "your own setting is used"
    if game.get("launcher") and "PROTON_USE_WOW64" in local._read_text(game["launcher"]):
        return False, "the game's own launcher decides it"
    if choice == "off":
        return False, "64-bit mode is off for this game"
    if not (game.get("prefix") or game.get("tool") or proton_folder):
        return False, ""
    if choice == "on":
        return True, "64-bit mode is on for this game"
    if prof.get("hud") == "off":
        return False, "the overlay is off for this game"
    if mangohud_32bit():
        return False, "a 32-bit overlay is installed"
    if proton_folder and not proton_knows(proton_folder):
        return False, "this Proton build has no 64-bit mode for 32-bit games"
    return True, "runs in 64-bit mode so the overlay works"
