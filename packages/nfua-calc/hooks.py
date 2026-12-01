"""The Calculator's settings as seen by `nfua-calc --status / --get / --set` (hook round
2026-11-14, notes/hooks-round-2026-11-14.md). Standard library + engine constants only: run.py
answers the hooks without loading Qt.

Keys are the settings file's own keys (dotted = nested), so `--set` when the calculator is not
running writes exactly what the calculator itself would write."""

import os

import engine as E
from nfua_common import apps, cli, config, paths

LAYOUTS = ("auto", "narrow", "wide", "bits")
APP = "calc"                    # ~/.config/nfua/calc


def old_config_dir():
    """The settings folder of the name before the rename (from the shell's transition table)."""
    olds = apps.names("nfua-calc", "folder")[1:]
    return os.path.join(config.config_home(), olds[0]) if olds else None


def migrate():
    """Once: copy the old settings folder to ~/.config/nfua/calc (copy, never move; the old copy
    stays until phase 4). Nothing when $NFUA_CALC_CONFIG_DIR is set or there is no old folder."""
    if os.environ.get("NFUA_CALC_CONFIG_DIR"):
        return {"done": False, "why": "config dir from the environment"}
    old = old_config_dir()
    if not old:
        return {"done": False, "why": "no old"}
    try:
        return paths.migrate(APP, old)
    except OSError as e:
        return {"done": False, "why": "copy failed: %s" % e}


def config_file():
    """settings.json; $NFUA_CALC_CONFIG_DIR moves the folder (tests)."""
    d = os.environ.get("NFUA_CALC_CONFIG_DIR")
    return os.path.join(d, "settings.json") if d else paths.config_dir(APP, "settings.json")


def choice(canon, what):
    """Case-insensitive pick from `canon`, returning the spelling the settings file uses
    (cli.Word lowercases, which does not fit QWORD / DEC / Volume)."""
    by_lower = {c.lower(): c for c in canon}

    def parse(value):
        if isinstance(value, str) and value.strip().lower() in by_lower:
            return by_lower[value.strip().lower()]
        raise ValueError("must be one of: %s" % ", ".join(canon))
    return cli.Custom(canon[0] if what is None else what[0], parse, what[1] if what else "",
                      takes=", ".join(canon))


def geometry(value):
    """[x, y, w, h] in device pixels: a JSON list or "x,y,w,h"."""
    if isinstance(value, str):
        t = value.strip().strip("[]")
        value = [p for p in t.replace(" ", ",").split(",") if p]
    try:
        g = [int(v) for v in value]
    except (TypeError, ValueError):
        raise ValueError("needs x,y,w,h (whole numbers)") from None
    if len(g) != 4 or g[2] <= 0 or g[3] <= 0 or any(isinstance(v, bool) for v in value) \
            or any(abs(v) > 100000 for v in g):
        raise ValueError("needs x,y,w,h with w and h above 0")
    return g


def _code(value):
    """An ISO 4217 code ('usd' -> 'USD')."""
    if isinstance(value, str) and len(value.strip()) == 3 and value.strip().isalpha():
        return value.strip().upper()
    raise ValueError("needs a three-letter currency code (UAH, USD, EUR ...)")


KEYS = {
    "mode": choice(("standard", "scientific", "programmer", "converter", "currency"), ("standard", "the open mode")),
    "currency.from": cli.Custom("UAH", lambda v: _code(v), "Currency: the 'from' currency (ISO code)", takes="ISO code"),
    "currency.to": cli.Custom("USD", lambda v: _code(v), "Currency: the 'to' currency (ISO code)", takes="ISO code"),
    "scientific.angle": choice(("DEG", "RAD", "GRAD"), ("DEG", "Scientific angle unit")),
    "category": choice(tuple(E.CATEGORIES), ("Length", "converter category")),
    "programmer.word": choice(tuple(E.WORD_BITS), ("QWORD", "Programmer word size")),
    "programmer.base": choice(tuple(E.BASES), ("DEC", "Programmer input base")),
    "programmer.shift": choice(E.SHIFT_MODES, ("arithmetic", "Programmer bit shift mode")),
    "programmer.layout": choice(LAYOUTS, ("auto", "Programmer layout (auto = by width)")),
    "dock_tab": choice(("history", "memory"), ("history", "tab of the docked side panel")),
    "maximized": cli.Bool(False, "window maximised"),
    "geometry": cli.Custom(None, geometry, "window place and size (device px; frame x, y, client w, h)",
                           takes="x,y,w,h"),
}
