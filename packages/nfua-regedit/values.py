"""Typed values of the Registry Editor and their regedit faces (no Qt).

A Val holds either a GLib.Variant (xfconf and dconf keep GVariant types) or, for the shell apps'
own options, a plain JSON value. regedit's REG_* names are only a face over the real type:

    s                      REG_SZ
    d                      REG_SZ, Type column "REG_SZ (double)"
    b                      REG_DWORD 0 / 1 (the tooltip and the edit box say it is a boolean)
    i u n q y              REG_DWORD
    x t                    REG_QWORD
    as, av of one type     REG_MULTI_SZ (one item per line)
    av of mixed types      REG_MULTI_SZ, read-only
    anything else (dconf)  REG_SZ "(GVariant TYPE)", edited as GVariant text of that type
    JSON from an app       mapped the same way: bool -> b, int -> i or x, float -> d, str -> s,
                           list of str -> as; objects and mixed lists -> REG_SZ "(JSON)", read-only

The text form used by Export / Import is `TYPE:TEXT`, TYPE the GVariant type string (or `json`),
TEXT the GVariant (or JSON) text, which round-trips exactly."""

import json

from gi.repository import GLib

INTS = {"i": (-2**31, 2**31 - 1), "u": (0, 2**32 - 1), "n": (-2**15, 2**15 - 1),
        "q": (0, 2**16 - 1), "y": (0, 255), "x": (-2**63, 2**63 - 1), "t": (0, 2**64 - 1)}
DWORDS = "iunqyb"
QWORDS = "xt"


class Bad(ValueError):
    """A value text that does not fit the type."""


class Val:
    __slots__ = ("sig", "v")

    def __init__(self, sig, v):
        self.sig = sig          # GVariant type string, or "json"
        self.v = v              # GLib.Variant (sig != "json") or the JSON value

    # -------------------------------------------------------------- building
    @classmethod
    def of_variant(cls, var):
        return cls(var.get_type_string(), var)

    @classmethod
    def of_json(cls, obj):
        """An app's JSON value, mapped to a GVariant type where one fits exactly."""
        if isinstance(obj, bool):
            return cls("b", GLib.Variant("b", obj))
        if isinstance(obj, int):
            if INTS["i"][0] <= obj <= INTS["i"][1]:
                return cls("i", GLib.Variant("i", obj))
            if INTS["x"][0] <= obj <= INTS["x"][1]:
                return cls("x", GLib.Variant("x", obj))
        if isinstance(obj, float):
            return cls("d", GLib.Variant("d", obj))
        if isinstance(obj, str):
            return cls("s", GLib.Variant("s", obj))
        if isinstance(obj, list) and all(isinstance(x, str) for x in obj):
            return cls("as", GLib.Variant("as", obj))
        return cls("json", obj)

    @classmethod
    def new(cls, sig, py):
        if sig == "json":
            return cls("json", py)
        if sig == "av":
            return cls("av", GLib.Variant("av", [x if isinstance(x, GLib.Variant) else GLib.Variant("s", str(x))
                                                 for x in py]))
        return cls(sig, GLib.Variant(sig, py))

    # -------------------------------------------------------------- reading
    def py(self):
        if self.sig == "json":
            return self.v
        return self.v.unpack()

    def json_value(self):
        """The value as an app's --set takes it (apps only)."""
        if self.sig == "json":
            return self.v
        if self.sig == "av":
            return [x.unpack() for x in self.items()]
        return self.v.unpack()

    def items(self):
        """Elements of an array value (GLib.Variant each; for 'av' the inner values)."""
        if self.sig == "av":
            return [self.v.get_child_value(i).get_variant() for i in range(self.v.n_children())]
        if self.sig.startswith("a") and self.sig != "a":
            return [self.v.get_child_value(i) for i in range(self.v.n_children())]
        return []

    def item_sig(self):
        """The one type of all elements of an array, '' for mixed, 's' for an empty 'av'."""
        if self.sig == "as":
            return "s"
        if self.sig == "av":
            sigs = {x.get_type_string() for x in self.items()}
            if not sigs:
                return "s"
            return sigs.pop() if len(sigs) == 1 else ""
        return self.sig[1:] if self.sig.startswith("a") else ""

    def is_multi(self):
        return self.sig in ("as", "av") or (self.sig.startswith("a") and self.sig[1:] in INTS.keys() | {"b", "d"})

    def reg_type(self):
        s = self.sig
        if s == "s":
            return "REG_SZ"
        if s == "d":
            return "REG_SZ (double)"
        if s in DWORDS:
            return "REG_DWORD"
        if s in QWORDS:
            return "REG_QWORD"
        if self.is_multi():
            return "REG_MULTI_SZ"
        if s == "json":
            return "REG_SZ (JSON)"
        return "REG_SZ (GVariant %s)" % s

    def editable(self):
        """Can a dialog edit it: mixed arrays and JSON objects cannot."""
        if self.sig == "json":
            return False
        if self.is_multi():
            return self.item_sig() != "" and (self.item_sig() in ("s", "d", "b") or self.item_sig() in INTS)
        return True

    def dialog(self):
        """Which edit box: 'string', 'dword', 'qword', 'bool', 'multi', 'double', 'gvariant'."""
        s = self.sig
        if s == "s":
            return "string"
        if s == "d":
            return "double"
        if s == "b":
            return "bool"
        if s in "iunqy":
            return "dword"
        if s in QWORDS:
            return "qword"
        if self.is_multi():
            return "multi"
        return "gvariant"

    def number(self):
        p = self.py()
        return int(p) if not isinstance(p, bool) else (1 if p else 0)

    def data_text(self):
        """The Data column, as regedit shows it."""
        s = self.sig
        if s == "s":
            return self.py()
        if s in DWORDS:
            n = self.number()
            return "0x%08x (%d)" % (n & 0xFFFFFFFF, n)
        if s in QWORDS:
            n = self.number()
            return "0x%016x (%d)" % (n & 0xFFFFFFFFFFFFFFFF, n)
        if s == "d":
            return item_text(self.v)
        if self.is_multi():
            return " ".join(item_text(x) for x in self.items())
        if s == "json":
            return json.dumps(self.v, ensure_ascii=False)
        return self.v.print_(False)

    def tooltip(self):
        s = self.sig
        if s == "b":
            return "A boolean (true / false), shown as a DWORD: 1 = true, 0 = false."
        if s == "d":
            return "A floating point number (double), shown as a string."
        if s in "iunqy":
            return {"i": "A signed 32-bit integer.", "u": "An unsigned 32-bit integer.",
                    "n": "A signed 16-bit integer.", "q": "An unsigned 16-bit integer.",
                    "y": "A byte (0 to 255)."}[s]
        if s in QWORDS:
            return "A signed 64-bit integer." if s == "x" else "An unsigned 64-bit integer."
        if s == "av" and self.item_sig() == "":
            return "An array of mixed types (%s): shown as REG_MULTI_SZ, read-only here." % ", ".join(
                sorted({x.get_type_string() for x in self.items()}))
        if self.is_multi():
            return "An array of %s, one item per line." % ITEM_NAMES.get(self.item_sig(), self.item_sig())
        if s == "json":
            return "An app setting that is a JSON object or a mixed list: read-only here."
        if s != "s":
            return "A GVariant of type %s, edited as GVariant text." % s
        return ""

    # -------------------------------------------------------------- text form (Export / Import)
    def to_text(self):
        if self.sig == "json":
            return "json:" + json.dumps(self.v, ensure_ascii=False, sort_keys=True)
        return "%s:%s" % (self.sig, self.v.print_(False))

    @classmethod
    def from_text(cls, text):
        sig, sep, rest = text.partition(":")
        if not sep or not sig:
            raise Bad("no type before ':' in %r" % text[:40])
        if sig == "json":
            try:
                return cls("json", json.loads(rest))
            except ValueError as e:
                raise Bad("bad JSON: %s" % e)
        if not GLib.VariantType.string_is_valid(sig):
            raise Bad("unknown type %r" % sig)
        try:
            var = GLib.Variant.parse(GLib.VariantType.new(sig), rest, None, None)
        except GLib.Error as e:
            raise Bad("bad %s value: %s" % (sig, e.message))
        return cls(sig, var)

    def __eq__(self, other):
        return isinstance(other, Val) and self.sig == other.sig and (
            self.v == other.v if self.sig == "json" else self.v.equal(other.v))

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash(self.to_text())

    def __repr__(self):
        return "Val(%s)" % self.to_text()


ITEM_NAMES = {"s": "strings", "i": "32-bit integers", "u": "unsigned 32-bit integers", "b": "booleans",
              "d": "doubles", "x": "64-bit integers", "t": "unsigned 64-bit integers",
              "n": "16-bit integers", "q": "unsigned 16-bit integers", "y": "bytes"}


def item_text(var):
    """One element as a line of the Multi-String box."""
    s = var.get_type_string()
    if s == "s":
        return var.get_string()
    if s == "b":
        return "true" if var.get_boolean() else "false"
    if s == "d":
        r = repr(var.get_double())
        return r[:-2] if r.endswith(".0") else r
    if s in INTS:
        return str(var.unpack())
    return var.print_(False)


# ------------------------------------------------------------------ parsing what the user typed
def parse_int(text, sig, base=10):
    t = text.strip().lower()
    if not t:
        raise Bad("Value data is empty.")
    try:
        if base == 16:
            n = int(t[2:] if t.startswith("0x") else t, 16)
        else:
            n = int(t, 10)
    except ValueError:
        raise Bad("%r is not a %s number." % (text.strip(), "hexadecimal" if base == 16 else "decimal"))
    lo, hi = INTS[sig]
    if base == 16 and n > hi and sig in ("i", "n", "x"):
        bits = {"i": 32, "n": 16, "x": 64}[sig]   # hexadecimal of a negative number (two's complement)
        if n < (1 << bits):
            n -= 1 << bits
    if not lo <= n <= hi:
        raise Bad("The number must be between %d and %d for this type." % (lo, hi))
    return n


def parse_double(text):
    try:
        f = float(text.strip())
    except ValueError:
        raise Bad("%r is not a number (use a point for decimals)." % text.strip())
    if f != f or f in (float("inf"), float("-inf")):
        raise Bad("Not a finite number.")
    return f


def parse_bool(text):
    t = text.strip().lower()
    if t in ("1", "true", "0x1", "0x00000001", "yes", "on"):
        return True
    if t in ("0", "false", "0x0", "0x00000000", "no", "off"):
        return False
    raise Bad("A boolean takes 1 (true) or 0 (false).")


def parse_item(text, sig):
    if sig == "s":
        return GLib.Variant("s", text)
    if sig == "b":
        return GLib.Variant("b", parse_bool(text))
    if sig == "d":
        return GLib.Variant("d", parse_double(text))
    if sig in INTS:
        return GLib.Variant(sig, parse_int(text, sig))
    raise Bad("Items of type %s cannot be typed here." % sig)


def multi_from_lines(lines, like):
    """A new array value of the same kind as `like` from the box's lines (empty lines dropped,
    as regedit does)."""
    lines = [ln for ln in lines if ln != ""]
    isig = like.item_sig() if like is not None else "s"
    items = [parse_item(ln, isig) for ln in lines]
    if like is not None and like.sig == "av":
        return Val("av", GLib.Variant("av", items))
    sig = like.sig if like is not None else "as"
    return Val(sig, GLib.Variant(sig, [x.unpack() for x in items]))


def gvariant_from_text(text, sig):
    try:
        return Val(sig, GLib.Variant.parse(GLib.VariantType.new(sig), text, None, None))
    except GLib.Error as e:
        raise Bad("Not a GVariant of type %s: %s" % (sig, e.message))


# New values (Edit > New): regedit's names, and what each one makes in a settings store.
NEW_KINDS = [
    ("string", "&String Value", "s"),
    ("binary", "&Binary Value", None),               # no binary type in xfconf / dconf: greyed
    ("dword", "&DWORD (32-bit) Value", "i"),
    ("qword", "&QWORD (64-bit) Value", "x"),
    ("multi", "&Multi-String Value", "as"),
    ("expand", "&Expandable String Value", None),     # no expansion in xfconf / dconf: greyed
    ("bool", "B&oolean Value (0 / 1)", "b"),         # not in regedit: xfconf has many booleans
]


def default_for(sig):
    return {"s": Val("s", GLib.Variant("s", "")), "i": Val("i", GLib.Variant("i", 0)),
            "x": Val("x", GLib.Variant("x", 0)), "as": Val("as", GLib.Variant("as", [])),
            "av": Val("av", GLib.Variant("av", [])), "b": Val("b", GLib.Variant("b", False))}[sig]
