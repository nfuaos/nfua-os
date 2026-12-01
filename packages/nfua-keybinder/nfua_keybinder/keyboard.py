"""Keyboard geometry in key units (1 u = one letter key): a full-size board (function row, main
block, navigation cluster, arrows, numpad) plus a strip of extra keys (media and the extra keys
that have bindings). Key names are XKB key names (evdev)."""

# rows: (y, [(x, key, width, height), ...]); built from compact row descriptions below
_ROWS = [
    (0.0, [(0, "ESC", 1), (2, "FK01", 1), (3, "FK02", 1), (4, "FK03", 1), (5, "FK04", 1),
           (6.5, "FK05", 1), (7.5, "FK06", 1), (8.5, "FK07", 1), (9.5, "FK08", 1),
           (11, "FK09", 1), (12, "FK10", 1), (13, "FK11", 1), (14, "FK12", 1),
           (15.25, "PRSC", 1), (16.25, "SCLK", 1), (17.25, "PAUS", 1)]),
    (1.25, ["TLDE", "AE01", "AE02", "AE03", "AE04", "AE05", "AE06", "AE07", "AE08", "AE09", "AE10",
            "AE11", "AE12", ("BKSP", 2),
            (15.25, "INS", 1), (16.25, "HOME", 1), (17.25, "PGUP", 1),
            (18.5, "NMLK", 1), (19.5, "KPDV", 1), (20.5, "KPMU", 1), (21.5, "KPSU", 1)]),
    (2.25, [("TAB", 1.5), "AD01", "AD02", "AD03", "AD04", "AD05", "AD06", "AD07", "AD08", "AD09",
            "AD10", "AD11", "AD12", ("BKSL", 1.5),
            (15.25, "DELE", 1), (16.25, "END", 1), (17.25, "PGDN", 1),
            (18.5, "KP7", 1), (19.5, "KP8", 1), (20.5, "KP9", 1), (21.5, "KPAD", 1, 2)]),
    (3.25, [("CAPS", 1.75), "AC01", "AC02", "AC03", "AC04", "AC05", "AC06", "AC07", "AC08", "AC09",
            "AC10", "AC11", ("RTRN", 2.25),
            (18.5, "KP4", 1), (19.5, "KP5", 1), (20.5, "KP6", 1)]),
    (4.25, [("LFSH", 2.25), "AB01", "AB02", "AB03", "AB04", "AB05", "AB06", "AB07", "AB08", "AB09",
            "AB10", ("RTSH", 2.75),
            (16.25, "UP", 1),
            (18.5, "KP1", 1), (19.5, "KP2", 1), (20.5, "KP3", 1), (21.5, "KPEN", 1, 2)]),
    (5.25, [("LCTL", 1.25), ("LWIN", 1.25), ("LALT", 1.25), ("SPCE", 6.25), ("RALT", 1.25),
            ("RWIN", 1.25), ("COMP", 1.25), ("RCTL", 1.25),
            (15.25, "LEFT", 1), (16.25, "DOWN", 1), (17.25, "RGHT", 1),
            (18.5, "KP0", 2), (20.5, "KPDL", 1)]),
]

WIDTH = 22.5
EXTRA_Y = -1.35           # the extra-keys strip above the board
HEIGHT = 6.25
# extra keys always shown (when the keymap has them), by keysym
EXTRA_DEFAULT = ["XF86AudioMute", "XF86AudioLowerVolume", "XF86AudioRaiseVolume",
                 "XF86AudioPrev", "XF86AudioPlay", "XF86AudioNext"]


class Key:
    __slots__ = ("name", "x", "y", "w", "h", "extra", "keysym")

    def __init__(self, name, x, y, w=1.0, h=1.0, extra=False, keysym=None):
        self.name, self.x, self.y, self.w, self.h = name, x, y, w, h
        self.extra = extra
        self.keysym = keysym

    def __repr__(self):
        return "<Key %s %.2f,%.2f %.2fx%.2f>" % (self.name, self.x, self.y, self.w, self.h)


def board():
    """[Key] of the main board (no extra strip)."""
    out = []
    for y, items in _ROWS:
        x = 0.0
        for it in items:
            if isinstance(it, str):
                out.append(Key(it, x, y))
                x += 1
            elif len(it) == 2:
                out.append(Key(it[0], x, y, it[1]))
                x += it[1]
            else:
                kx, name, w = it[0], it[1], it[2]
                h = it[3] if len(it) > 3 else 1
                out.append(Key(name, kx, y, w, h))
    return out


def all_keys():
    return {k.name for k in board()}


def extra_strip(keymap, bound_keys=()):
    """[Key] of the extra strip: the default media keys plus every bound key that is not on the
    board (XKB key names, or `sym:<keysym>` for a keysym the keymap does not have). Right-aligned
    above the numpad / navigation cluster, wrapping to the left."""
    names, syms, seen_syms = [], {}, set()
    for s in EXTRA_DEFAULT:
        ks = keymap.find(s) if keymap else []
        if ks:
            names.append(ks[0])
            syms[ks[0]] = s
            seen_syms.add(s)
    on_board = all_keys()
    for k in sorted(bound_keys):
        if k not in on_board and k not in names:
            if k.startswith("sym:"):
                s = k[4:]
                if s in seen_syms:
                    continue
                seen_syms.add(s)
                syms[k] = s
            elif keymap:
                s = keymap.sym(k, 0, 0)
                if s and s in seen_syms:
                    continue
                if s:
                    seen_syms.add(s)
                syms[k] = s
            names.append(k)
    out = []
    x = WIDTH - len(names) * 1.0
    x = max(x, 0)
    for n in names:
        out.append(Key(n, x, EXTRA_Y, 1.0, 1.0, extra=True, keysym=syms.get(n)))
        x += 1.0
    return out
