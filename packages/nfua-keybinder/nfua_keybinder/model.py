"""One key binding, whatever its source."""
from . import combo

KINDS = ("program", "shell", "window", "remap", "disabled")
STATES = ("active", "inactive", "missing", "planned")
# states that take a key: shown on the keyboard map, counted, warned about by --plan
# (planned = a watcher of a program that is not installed yet: its keys are reserved)
SHOWN = ("active", "missing", "planned")


class Binding:
    def __init__(self, bid, mods, keysym, kind, label, source, where, action, trigger=None,
                 state="active", default=None, changed=False, editable=False, note="", accel=None):
        self.id = bid
        self.mods = frozenset(mods)
        self.keysym = keysym
        self.trigger = trigger
        self.kind = kind if kind in KINDS else "program"
        self.label = label
        self.source = source          # {"id", "label"}
        self.where = where            # file / property / program it was read from
        self.action = action          # {"type": "command" | "wm" | "remap" | "watcher", "value": ...}
        self.state = state
        self.default = default        # the default's action dict when the live one differs
        self.changed = changed
        self.editable = editable
        self.note = note
        self.display = None           # combo text of its own (a remapped physical key)
        self.chord = None             # modifier-only chord (set of mods), shown as the whole chord
        self.place_syms = None        # keysyms that place it (default: [keysym])
        self.accel = accel or (combo.to_accel(self.mods, keysym) if keysym else None)
        self.keys = []                # physical key names (filled by readers.place)
        self.expected_by = []         # shell apps that expect this key (apps.toml hotkeys)

    @property
    def combo(self):
        if self.display:
            return self.display
        if self.chord:
            return combo.text(self.chord, None, self.trigger)
        return combo.text(self.mods, self.keysym, self.trigger)

    @property
    def layer(self):
        return combo.layer_name(self.mods)

    def as_dict(self):
        d = {"id": self.id, "combo": self.combo, "accel": self.accel,
             "mods": [m for m in combo.MODS if m in self.mods], "keysym": self.keysym,
             "trigger": self.trigger, "layer": self.layer, "keys": list(self.keys),
             "kind": self.kind, "label": self.label, "action": self.action,
             "source": self.source, "where": self.where, "state": self.state,
             "changed": self.changed, "default": self.default, "editable": self.editable}
        if self.note:
            d["note"] = self.note
        if self.expected_by:
            d["expected_by"] = list(self.expected_by)
        return d

    def matches(self, text):
        """Search: 'alt+s', 'terminal', a source name ..."""
        t = text.strip().lower()
        if not t:
            return False
        hay = " ".join(str(x) for x in (self.combo, self.label, self.accel or "",
                                        self.action.get("value", ""), self.source.get("label", ""),
                                        self.kind)).lower()
        if t in hay:
            return True
        compact = t.replace(" ", "")
        return compact == self.combo.lower().replace(" ", "")

    def __repr__(self):
        return "<Binding %s %s -> %s (%s)>" % (self.combo, self.keys, self.label, self.source.get("id"))
