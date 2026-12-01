"""The keyboard map, compiled OFFLINE through libxkbcommon (ctypes).

Nothing here talks to an X server except `query_names()`, which only READS the rules names of
the app's own display (`setxkbmap -query`). Compiling a keymap from rules names gives what the
X server has: the label of every key per layout group, which physical key gives a keysym, and,
by compiling with and without each option, what every XKB option changes."""
import ctypes
import os
import shutil
import subprocess

RULES_DIR = "/usr/share/X11/xkb/rules"
ENV_SPEC = "NFUA_KEYBINDER_XKB"     # stand-in: "rules=evdev;model=pc105;layout=us,ua;variant=;options=caps:menu"


class Names(ctypes.Structure):
    _fields_ = [(n, ctypes.c_char_p) for n in ("rules", "model", "layout", "variant", "options")]


_lib = None


def _load():
    global _lib
    if _lib is None:
        L = ctypes.CDLL("libxkbcommon.so.0")
        P = ctypes.c_void_p
        L.xkb_context_new.restype = P
        L.xkb_context_new.argtypes = [ctypes.c_int]
        L.xkb_context_unref.argtypes = [P]
        L.xkb_keymap_new_from_names.restype = P
        L.xkb_keymap_new_from_names.argtypes = [P, ctypes.POINTER(Names), ctypes.c_int]
        L.xkb_keymap_unref.argtypes = [P]
        L.xkb_keymap_min_keycode.argtypes = [P]
        L.xkb_keymap_max_keycode.argtypes = [P]
        L.xkb_keymap_key_get_name.restype = ctypes.c_char_p
        L.xkb_keymap_key_get_name.argtypes = [P, ctypes.c_uint32]
        L.xkb_keymap_num_layouts_for_key.argtypes = [P, ctypes.c_uint32]
        L.xkb_keymap_num_levels_for_key.argtypes = [P, ctypes.c_uint32, ctypes.c_uint32]
        L.xkb_keymap_key_get_syms_by_level.argtypes = [P, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
                                                       ctypes.POINTER(ctypes.POINTER(ctypes.c_uint32))]
        L.xkb_keymap_num_layouts.argtypes = [P]
        L.xkb_keymap_layout_get_name.restype = ctypes.c_char_p
        L.xkb_keymap_layout_get_name.argtypes = [P, ctypes.c_uint32]
        L.xkb_keysym_get_name.argtypes = [ctypes.c_uint32, ctypes.c_char_p, ctypes.c_size_t]
        L.xkb_keysym_to_utf8.argtypes = [ctypes.c_uint32, ctypes.c_char_p, ctypes.c_size_t]
        L.xkb_keysym_from_name.restype = ctypes.c_uint32
        L.xkb_keysym_from_name.argtypes = [ctypes.c_char_p, ctypes.c_int]
        _lib = L
    return _lib


def available():
    try:
        _load()
        return True
    except OSError:
        return False


class Spec:
    """XKB rules names (what `setxkbmap -query` prints)."""

    def __init__(self, rules="evdev", model="pc105", layout="us", variant="", options=""):
        self.rules = rules or "evdev"
        self.model = model or "pc105"
        self.layout = layout or "us"
        self.variant = variant or ""
        self.options = options or ""
        self.origin = "default"

    @property
    def layouts(self):
        return [x for x in self.layout.split(",")]

    @property
    def option_list(self):
        return [o for o in self.options.split(",") if o]

    def with_options(self, options):
        s = Spec(self.rules, self.model, self.layout, self.variant, ",".join(options))
        s.origin = self.origin
        return s

    def as_dict(self):
        return {"rules": self.rules, "model": self.model, "layout": self.layout,
                "variant": self.variant, "options": self.option_list, "origin": self.origin}

    def key(self):
        return (self.rules, self.model, self.layout, self.variant, self.options)


def parse_query(text):
    """`setxkbmap -query` output -> Spec."""
    d = {}
    for line in text.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            d[k.strip()] = v.strip()
    return Spec(d.get("rules"), d.get("model"), d.get("layout"), d.get("variant"), d.get("options"))


def parse_env(text):
    d = {}
    for part in text.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            d[k.strip()] = v.strip()
    return Spec(d.get("rules"), d.get("model"), d.get("layout"), d.get("variant"), d.get("options"))


def query_names(display=None):
    """The rules names in use: $NFUA_KEYBINDER_XKB, else `setxkbmap -query` on the display (read
    only), else the plain default. `.origin` says which."""
    env = os.environ.get(ENV_SPEC)
    if env:
        s = parse_env(env)
        s.origin = "environment"
        return s
    display = display or os.environ.get("DISPLAY")
    exe = shutil.which("setxkbmap")
    if display and exe:
        try:
            r = subprocess.run([exe, "-display", display, "-query"], capture_output=True, text=True,
                               timeout=5)
            if r.returncode == 0 and "layout" in r.stdout:
                s = parse_query(r.stdout)
                s.origin = "display"
                return s
        except (OSError, subprocess.TimeoutExpired):
            pass
    return Spec()


def keysym_value(name):
    """The keysym number of NAME (aliases such as Page_Up = Prior give the same number); 0 when
    unknown. Exact case first, then case-insensitive."""
    L = _load()
    v = L.xkb_keysym_from_name(name.encode("utf-8", "replace"), 0)
    if v == 0:
        v = L.xkb_keysym_from_name(name.encode("utf-8", "replace"), 1)
    return v


def _sym_name(L, sym):
    b = ctypes.create_string_buffer(64)
    L.xkb_keysym_get_name(sym, b, 64)
    return b.value.decode("ascii", "replace")


def _sym_char(L, sym):
    b = ctypes.create_string_buffer(8)
    n = L.xkb_keysym_to_utf8(sym, b, 8)
    if n <= 0:
        return ""
    ch = b.value.decode("utf-8", "replace")
    return ch if ch.isprintable() and not ch.isspace() else ""


class Keymap:
    """keys: {key name: [[(keysym name, char) per level] per layout group]}; layout_names."""

    def __init__(self, spec):
        self.spec = spec
        self.keys = {}
        self.codes = {}
        self.layout_names = []
        L = _load()
        ctx = L.xkb_context_new(0)
        if not ctx:
            raise RuntimeError("xkbcommon: no context")
        try:
            n = Names(spec.rules.encode(), spec.model.encode(), spec.layout.encode(),
                      spec.variant.encode(), spec.options.encode())
            km = L.xkb_keymap_new_from_names(ctx, ctypes.byref(n), 0)
            if not km:
                raise ValueError("xkbcommon could not compile %r" % (spec.as_dict(),))
            try:
                for i in range(L.xkb_keymap_num_layouts(km)):
                    nm = L.xkb_keymap_layout_get_name(km, i)
                    self.layout_names.append(nm.decode("utf-8", "replace") if nm else "")
                for kc in range(L.xkb_keymap_min_keycode(km), L.xkb_keymap_max_keycode(km) + 1):
                    name = L.xkb_keymap_key_get_name(km, kc)
                    if not name:
                        continue
                    groups = []
                    for g in range(L.xkb_keymap_num_layouts_for_key(km, kc)):
                        levels = []
                        for lv in range(min(L.xkb_keymap_num_levels_for_key(km, kc, g), 4)):
                            p = ctypes.POINTER(ctypes.c_uint32)()
                            c = L.xkb_keymap_key_get_syms_by_level(km, kc, g, lv, ctypes.byref(p))
                            if c > 0:
                                levels.append((_sym_name(L, p[0]), _sym_char(L, p[0])))
                            else:
                                levels.append((None, ""))
                        groups.append(levels)
                    if any(sym for lv in groups for sym, _ in lv):
                        key = name.decode("ascii", "replace")
                        self.keys[key] = groups
                        self.codes[key] = kc
            finally:
                L.xkb_keymap_unref(km)
        finally:
            L.xkb_context_unref(ctx)
        self._index = None

    def sym(self, key, group=0, level=0):
        groups = self.keys.get(key)
        if not groups:
            return None
        g = groups[group] if group < len(groups) else groups[0]
        if level < len(g):
            return g[level][0]
        return None

    def char(self, key, group=0, level=0):
        groups = self.keys.get(key)
        if not groups:
            return ""
        g = groups[group] if group < len(groups) else groups[0]
        return g[level][1] if level < len(g) else ""

    def find(self, keysym):
        """Physical keys that give KEYSYM: first group 0 level 0, then level 1, then the other
        groups (a letter keysym also matches its other case)."""
        if self._index is None:
            idx = {}
            for key, groups in self.keys.items():
                for g, levels in enumerate(groups):
                    for lv, (sym, _) in enumerate(levels):
                        if sym:
                            idx.setdefault(keysym_value(sym), []).append((g, lv, key))
            for v in idx.values():
                v.sort()
            self._index = idx
        cands = list(self._index.get(keysym_value(keysym), []))
        if not cands and len(keysym) == 1 and keysym.isalpha():
            cands = list(self._index.get(keysym_value(keysym.swapcase()), []))
        if not cands:
            return []
        best = (cands[0][0], cands[0][1])
        return sorted({k for g, lv, k in cands if (g, lv) == best})


_cache = {}


def keymap(spec):
    k = spec.key()
    if k not in _cache:
        _cache[k] = Keymap(spec)
    return _cache[k]


def option_descriptions(rules="evdev"):
    """{option: text} from the rules' .lst file (empty when missing)."""
    out, groups = {}, {}
    path = os.path.join(RULES_DIR, rules + ".lst")
    try:
        with open(path, encoding="utf-8") as f:
            section = None
            for line in f:
                if line.startswith("!"):
                    section = line[1:].strip()
                    continue
                if section == "option" and line.strip():
                    parts = line.strip().split(None, 1)
                    if len(parts) == 2:
                        if ":" in parts[0]:
                            grp = groups.get(parts[0].split(":", 1)[0])
                            out[parts[0]] = (grp + ": " + parts[1]) if grp else parts[1]
                        else:
                            groups[parts[0]] = parts[1]
    except OSError:
        pass
    return out


def option_changes(spec):
    """[(option, key, group, level, before, after)] for each option of SPEC: keysyms that differ
    between the keymap without any option and with only that option."""
    base = keymap(spec.with_options([]))
    out = []
    for opt in spec.option_list:
        try:
            km = keymap(spec.with_options([opt]))
        except ValueError:
            out.append((opt, None, 0, 0, None, None))
            continue
        found = False
        for key in sorted(set(base.keys) | set(km.keys)):
            for lv in range(2):
                b, a = base.sym(key, 0, lv), km.sym(key, 0, lv)
                if b != a:
                    out.append((opt, key, 0, lv, b, a))
                    found = True
        if not found:
            out.append((opt, None, 0, 0, None, None))
    return out
