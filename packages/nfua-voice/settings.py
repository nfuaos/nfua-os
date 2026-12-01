"""Voice Commands' settings and actions for `nfua-voice --status / --get / --set / --do`
(nfua_common.cli; the Settings app reads the same key table through those words).

    ~/.config/nfua/voice/settings.json      the values (only the ones changed from the defaults)
    ~/.config/nfua/voice/aliases.conf       your spoken names (--do add_alias / remove_alias)

A value is read at every daemon start (the daemon ends after each command by default, so a
change applies at the next press). `keys` are Xfce shortcuts: `--set keys …` binds them at once
(hotkeys.py: free ones only, never a key that runs something else) and puts back the ones taken
off the list. $NFUA_VOICE_<KEY> still wins (tests, one-off runs).
Standard library + nfua_common only.
"""
import os
import re
import sys

import wire  # first: finds the library
import hotkeys
from nfua_common import cli, config

LANGS = ("layout", "auto", "en", "uk", "de", "pl", "fr", "es", "it", "ru", "cs", "pt", "nl")
KEYS = {
    "model": cli.Word("large-v3-turbo", ("large-v3-turbo", "large-v3", "medium", "small", "base"),
                      "the Whisper model (bigger = better, more GPU memory)"),
    "device": cli.Word("auto", ("auto", "cuda", "cpu"), "where Whisper runs: auto = the GPU when it works, else the CPU"),
    "cpu_model": cli.Word("small", ("large-v3-turbo", "large-v3", "medium", "small", "base"),
                          "the model on the CPU (a PC without a usable GPU; smaller = faster there)"),
    "engine": cli.Word("auto", ("auto", "own"),
                       "auto = use Dictation's model when it is loaded (no second model in GPU memory); own = always ours"),
    "language": cli.Word("layout", LANGS, "layout = the keyboard layout active at the key press; auto = detect"),
    "idle_s": cli.Int(0, -1, 3600, "seconds the model stays loaded after a command (0 = unload at once, -1 = always)"),
    "end_silence_s": cli.Num(0.8, 0.3, 3.0, "this much silence after speech ends listening"),
    "no_speech_s": cli.Num(5, 1, 30, "listening ends after this long without speech"),
    "max_s": cli.Num(12, 3, 60, "listening ends after this long anyway"),
    "confirm_s": cli.Num(8, 2, 30, "how long a 'Did you mean' offer waits for the second press"),
    "beam_size": cli.Int(5, 1, 10, "Whisper's beam size (more = a little better, slower)"),
    "keys": cli.Custom("<Super>c,Menu", lambda v: ",".join(hotkeys.parse(v)),
                       "shortcuts that start listening: each free one is bound at once, one that runs something "
                       "else is left alone (Key Binder shows and rebinds them)",
                       takes="key combinations, e.g. <Super>c,Menu"),
    "add_alias": cli.Action("add or replace a spoken name: NAME=TARGET (a desktop id, url:..., folder:...)",
                            arg=cli.Text("", "NAME=TARGET")),
    "remove_alias": cli.Action("remove a spoken name", arg=cli.Text("", "NAME")),
}


def settings_file():
    return os.path.join(wire.config_dir(), "settings.json")


def aliases_file():
    return os.path.join(wire.config_dir(), "aliases.conf")


def value(key):
    """The value in force: $NFUA_VOICE_<KEY>, else the settings file, else the default."""
    spec = KEYS[key]
    raw = wire.env(key.upper())
    if raw is None:
        raw = config.cached(settings_file()).get(key, spec.default)
    try:
        return spec.parse(raw)
    except (cli.Bad, ValueError, TypeError):
        return spec.default


def aliases():
    """{spoken name as written: target} of aliases.conf, in file order."""
    out = {}
    try:
        with open(aliases_file(), encoding="utf-8") as f:
            for line in f:
                line = line.split("#", 1)[0].strip()
                if "=" in line:
                    k, v = (x.strip() for x in line.split("=", 1))
                    if k and v:
                        out[k] = v
    except OSError:
        pass
    return out


def _write_aliases(change):
    """Rewrite aliases.conf with CHANGE(lines) -> lines, keeping comments; atomic."""
    path = aliases_file()
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        lines = ["# Voice Commands: your spoken names (spoken name = desktop id | url:... | folder:...)"]
    lines = change(lines)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = path + ".tmp%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)


def _is(line, name):
    left = line.split("#", 1)[0].split("=", 1)[0].strip().lower()
    return "=" in line.split("#", 1)[0] and re.sub(r"\s+", " ", left) == re.sub(r"\s+", " ", name.strip().lower())


def add_alias(arg):
    if "=" not in (arg or ""):
        raise cli.Bad("add_alias wants NAME=TARGET")
    name, target = (x.strip() for x in arg.split("=", 1))
    if not name or not target or "\n" in arg or "#" in arg:
        raise cli.Bad("add_alias wants NAME=TARGET (one line, no #)")
    _write_aliases(lambda lines: [ln for ln in lines if not _is(ln, name)] + ["%s = %s" % (name, target)])
    return {"added": name, "target": target}


def remove_alias(arg):
    name = (arg or "").strip()
    if not name:
        raise cli.Bad("remove_alias wants the NAME")
    if name.lower() not in {k.lower() for k in aliases()}:
        raise cli.Bad("no spoken name %r" % name)
    _write_aliases(lambda lines: [ln for ln in lines if not _is(ln, name)])
    return {"removed": name}


def write_many(changes):
    """`--set` (the client; never from an agent session): store, then bind a changed `keys` at once."""
    config.merge_write(settings_file(), changes)
    if "keys" in changes:
        for line in hotkeys.summary(hotkeys.bind(hotkeys.ins(), value("keys"))):
            print("nfua-voice: " + line, file=sys.stderr)


def write(key, value):
    write_many({key: value})


def do(name, arg):
    """`--do` runs here (the daemon has no settings socket): the aliases are a file."""
    if wire.may_write() is False:
        from nfua_common import automation
        raise cli.Bad(f"an {automation.label()} or a test harness never changes your spoken names")
    if name == "add_alias":
        return add_alias(arg)
    if name == "remove_alias":
        return remove_alias(arg)
    raise cli.Bad("unknown action %r" % name)
