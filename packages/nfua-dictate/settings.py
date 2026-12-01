"""Dictation's settings for `nfua-dictate --status / --get / --set` (nfua_common.cli; the
Settings app reads the same key table).

    ~/.config/nfua/dictate/settings.json      the values changed from the defaults

The daemon reads a value when it needs it (log_text, clip_restore_ms, flush_keys: at once;
model, language, idle_s, beam_size, best_of: at its next start, which is after 2 min idle by
default). `keys` are Xfce shortcuts: `--set keys …` binds them at once (hotkeys.py: free ones
only, never a key that runs something else) and puts back the ones taken off the list.
$NFUA_DICTATE_<KEY> still wins (tests, one-off runs). Standard library + nfua_common.
"""
import sys

import wire  # first: finds the library
import hotkeys
from nfua_common import cli, config

LANGS = ("layout", "auto", "en", "uk", "de", "pl", "fr", "es", "it", "ru", "cs", "pt", "nl")
KEYS = {
    "model": cli.Word("large-v3", ("large-v3", "large-v3-turbo", "medium", "small", "base"),
                      "the Whisper model (bigger = better, more GPU memory)"),
    "device": cli.Word("auto", ("auto", "cuda", "cpu"), "where Whisper runs: auto = the GPU when it works, else the CPU"),
    "cpu_model": cli.Word("small", ("large-v3-turbo", "large-v3", "medium", "small", "base"),
                          "the model on the CPU (a PC without a usable GPU; smaller = faster there)"),
    "language": cli.Word("layout", LANGS, "layout = the keyboard layout active at the press; auto = detect"),
    "idle_s": cli.Int(120, 0, 3600, "seconds the model stays loaded after dictation (0 = always)"),
    "beam_size": cli.Int(10, 1, 10, "Whisper's beam size (more = a little better, slower)"),
    "best_of": cli.Int(5, 1, 10, "candidates when Whisper falls back to sampling"),
    "clip_restore_ms": cli.Int(400, 0, 5000, "ms until the clipboard's old text is put back (0 = never)"),
    "live_text": cli.Bool(True, "show what is being heard in the pill while recording (a quick look every 2 s)"),
    "log_text": cli.Bool(False, "keep the dictated text in the log (for debugging only)"),
    "flush_keys": cli.Text("KP_0,KP_Insert,KP_Delete,KP_Decimal,<Super>Return",
                           "keys that send what was said so far while recording (X key names; "
                           "<Super>Return = Super+Enter, for keyboards without a number pad)"),
    "keys": cli.Custom("<Super>h,Scroll_Lock", lambda v: ",".join(hotkeys.parse(v)),
                       "shortcuts that start and stop dictation: each free one is bound at once, one that runs "
                       "something else is left alone (Key Binder shows and rebinds them)",
                       takes="key combinations, e.g. <Super>h,Scroll_Lock"),
}


def settings_file():
    return wire.settings_file()


def value(key):
    """The value in force: $NFUA_DICTATE_<KEY>, else the settings file, else the default."""
    spec = KEYS[key]
    raw = wire.env(key.upper())
    if raw is None:
        raw = config.cached(settings_file()).get(key, spec.default)
    try:
        return spec.parse(raw)
    except (cli.Bad, ValueError, TypeError):
        return spec.default


def write_many(changes):
    """`--set` (the client; never from an agent session): store, then bind a changed `keys` at once."""
    config.merge_write(settings_file(), changes)
    if "keys" in changes:
        for line in hotkeys.summary(hotkeys.bind(hotkeys.ins(), value("keys"))):
            print("nfua-dictate: " + line, file=sys.stderr)


def write(key, value):
    write_many({key: value})
