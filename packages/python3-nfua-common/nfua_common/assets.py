"""Icons by slot name (0.2.0): code asks for a SLOT, a manifest says where its picture comes from.

    from nfua_common import assets
    m = assets.load(os.path.join(HERE, "assets", "slots.json"))      # the app's own manifest
    r = m.resolve("taskbar.start", size=32)        # Resolved: r.kind, r.path, r.glyph, r.family ...
    r = assets.resolve("symbol.back", 16)          # the library's shared slots (data/slots.json)

    python3 -m nfua_common.assets --list  MANIFEST [--json]   the slot list (for the slot reports)
    python3 -m nfua_common.assets --check MANIFEST            schema, files, origins, known hashes (report only)
    python3 -m nfua_common.assets --check MANIFEST --release  the release gate (0.2.10): FAILS on origin
                                                              third-party / unknown, no source, a source not
                                                              found, a known third-party hash
    python3 -m nfua_common.assets --resolve MANIFEST SLOT [SIZE]
    python3 -m nfua_common.assets --refresh-launchers [APP...] [--plan] [--json]   (0.2.12) launcher
                                                              icons (hicolor) brought in line with
                                                              icons.json; prints "changed: N"
    python3 -m nfua_common.assets --undo-launchers [APP...] [--plan] [--json]      the files before

Manifest: ONE JSON FILE PER APP, `<repo>/assets/slots.json`, plus the library's shared one
(`nfua_common/data/slots.json`) for slots many apps draw (the symbol glyphs). Per app because
each app chat edits only its own repo, the brand check and the later public repos are per
app, and an app must carry its own pictures; shared slots are listed once so one assignment by
the user covers every app. JSON because Python, Qt / C++ (QJsonDocument) and shell tools (jq)
read it without extra packages.

    {"format": 1, "app": "taskbar", "root": "..",   root: what relative paths start from, relative
                                                    to this file's folder (".." = the repo; default ".")
     "slots": [
       {"id": "taskbar.start",                  unique; "<app>." prefix (the shared file: "symbol.")
        "where": "Start button, left end of the taskbar",
        "sizes": [16, 20, 24, 32, 40, 48],      logical pixels the app draws it at
        "current": "icons/start.png",           what is drawn today, relative to "root":
                                                a file, "glyph:U+E700" (a code point of the symbol
                                                font, see below) or "theme:<icon name>"; null = none
        "origin": "ours",                       of the current picture: one of ORIGINS ("free" = no
                                                picture yet: current null, a fluent: fallback only)
        "source": null,                         the user's choice, filled later: "<set>/<name>" (an icon of
                                                an icon set, e.g. "Taskbar & Tray/Power/restart") or a file
                                                ("Start Button/svg/nfua-logo-flat-mono.svg"); relative to
                                                the source roots (below), or absolute
        "fallback": "fluent:arrow_left",        free stand-in: "fluent:<name>" (Fluent UI System Icons,
                                                MIT, in data/fluent/) or "theme:<icon name>"; null = none
        "tint": false}                          true = a one-colour picture recoloured at paint time
     ]}

Shared glyph slots (0.2.13): the user's System UI Line set (data/ui-line/, tinted) draws the
`symbol.*` slots; those without a picture yet are origin "free" and draw their Fluent stand-in.
`slot_for_code(0xE70D)` names the slot that replaces an old symbol-font glyph
(data/codepoints.txt); nfua_common.qt.assets.draw_slot draws it in place of the font glyph.

Lookup order of `resolve(slot, size)` (0.2.4): the user's own choice from the icon choices file
(`user_file()`, written by NFUA Studio; step "user", its `tint` overrides the slot's), else the
manifest's `source` if a picture is found there, else the `current` picture if it can be drawn, else the `fallback`, else kind "none" (the app keeps what
it did). A "glyph:" current picture counts only while the symbol font role resolves to a family
the user chose that is installed (nfua_common.fonts); a "fluent:" fallback only while the Fluent
font and its name map are present (`fluent_files()`).

Source roots, searched in this order (the first that has the picture wins):
    $NFUA_ASSETS_DIR (a ':' list; e.g. the user's concepts folder while choosing, read only)
    ~/.local/share/nfua/assets      (the shipped assets repo, user install)
    /usr/local/share/nfua/assets, /usr/share/nfua/assets   (packaged)
The lookup never picks an icon, a set, a style or a logo variant itself: the source names them.
It only picks the FORMAT of that one icon for the size asked (the size's PNG, the SVG, the
nearest PNG; `svg-tintable/` first for a tinted slot).

Tinting: a slot with "tint": true is recoloured at paint time with a LOOK colour: a role of
nfua_common.theme (text, accent, dim_text ... of the mode in force) or "#rrggbb"
(`look_colour()`); a `currentColor` SVG gets the colour written in (`tinted_svg()`), a PNG is
filled through its alpha (nfua_common.qt.assets).

An icon-set folder in the layout of the user's concept sets is understood directly:
    <set>/svg/<name>.svg  <set>/svg-tintable/<name>.svg  <set>/png-full/<name>_<size>.png
    <set>/png-256/<name>-256.png  <set>/png-32/<name>-32.png
and a plain folder: <name>.svg, <name>_<size>.png, <name>-<size>.png, <name>.png.
"""
import hashlib
import json
import os
import re
import sys

FORMAT = 1
ORIGINS = ("ours", "microsoft", "unknown", "free")   # who made the CURRENT picture (2nd = to replace);
# "free" (0.2.13): no picture of ours yet, drawn by the free Fluent stand-in only (MIT, data/fluent/)
SHARED_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "slots.json")
FLUENT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "fluent")
FLUENT_FONT = "FluentSystemIcons-Regular.ttf"
FLUENT_MAP = "FluentSystemIcons-Regular.json"
FLUENT_FAMILY = "FluentSystemIcons-Regular"
PNG_SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256)
_ID = re.compile(r"^[a-z0-9][a-z0-9_-]*(\.[a-z0-9][a-z0-9_-]*)+$")
_GLYPH = re.compile(r"^glyph:U\+([0-9A-Fa-f]{4,6})$")
FIELDS = ("id", "where", "sizes", "current", "origin", "source", "fallback", "tint")


class Resolved:
    """What to draw: kind "file" (path, scalable), "glyph" (family, codepoint, font_file),
    "theme" (name) or "none"; `step` = which field gave it (source / current / fallback)."""

    def __init__(self, slot, kind="none", step=None, path=None, family=None, codepoint=None,
                 font_file=None, name=None, tint=False, size=None):
        self.slot, self.kind, self.step, self.path = slot, kind, step, path
        self.family, self.codepoint, self.font_file, self.name = family, codepoint, font_file, name
        self.tint, self.size = tint, size

    @property
    def scalable(self):
        return self.kind == "glyph" or (self.kind == "file" and str(self.path).endswith(".svg"))

    @property
    def glyph(self):
        return chr(self.codepoint) if self.codepoint is not None else ""

    def as_dict(self):
        return {k: getattr(self, k) for k in ("slot", "kind", "step", "path", "family", "codepoint",
                                              "font_file", "name", "tint", "size")}

    def __repr__(self):
        return "Resolved(%s)" % ", ".join("%s=%r" % kv for kv in self.as_dict().items() if kv[1] is not None)


class ManifestError(ValueError):
    pass


def problems(data):
    """Schema problems of a manifest's JSON data ([] = fine)."""
    out = []
    if not isinstance(data, dict):
        return ["the file is not a JSON object"]
    if data.get("format") != FORMAT:
        out.append("format must be %d" % FORMAT)
    if not isinstance(data.get("app"), str) or not data["app"]:
        out.append("app must be a name")
    if "root" in data and not isinstance(data["root"], str):
        out.append("root must be a relative folder")
    extra = set(data) - {"format", "app", "root", "slots"}
    if extra:
        out.append("unknown top-level fields %s" % ", ".join(sorted(extra)))
    slots = data.get("slots")
    if not isinstance(slots, list):
        return out + ["slots must be a list"]
    seen = set()
    for i, s in enumerate(slots):
        where = "slot %d" % i
        if not isinstance(s, dict):
            out.append(where + ": not an object")
            continue
        sid = s.get("id")
        where = "slot %r" % sid
        if not isinstance(sid, str) or not _ID.match(sid):
            out.append(where + ": id must look like app.name (lower case, dots)")
        elif sid in seen:
            out.append(where + ": id twice")
        seen.add(sid)
        extra = set(s) - set(FIELDS)
        if extra:
            out.append(where + ": unknown fields %s" % ", ".join(sorted(extra)))
        if not isinstance(s.get("where"), str) or not s.get("where"):
            out.append(where + ": where must say where it shows")
        sizes = s.get("sizes")
        if not isinstance(sizes, list) or not sizes or not all(isinstance(z, int) and 0 < z <= 1024 for z in sizes):
            out.append(where + ": sizes must be a list of pixel sizes")
        if s.get("origin") not in ORIGINS:
            out.append(where + ": origin must be one of %s" % "/".join(ORIGINS))
        for k in ("current", "source", "fallback"):
            if s.get(k) is not None and not isinstance(s.get(k), str):
                out.append(where + ": %s must be text or null" % k)
        cur = s.get("current") or ""
        if cur.startswith("glyph:") and not _GLYPH.match(cur):
            out.append(where + ": current glyph must be glyph:U+XXXX")
        fb = s.get("fallback") or ""
        if s.get("origin") == "free" and (s.get("current") or not fb.startswith("fluent:")):
            out.append(where + ": origin free means no current picture and a fluent:<name> fallback")
        if fb and not fb.startswith(("fluent:", "theme:")):
            out.append(where + ": fallback must be fluent:<name> or theme:<name>")
        if "tint" in s and not isinstance(s["tint"], bool):
            out.append(where + ": tint must be true or false")
    return out


class Manifest:
    def __init__(self, data, path=None):
        bad = problems(data)
        if bad:
            raise ManifestError("%s: %s" % (path or "manifest", "; ".join(bad)))
        self.path = os.path.abspath(path) if path else None
        here = os.path.dirname(self.path) if path else os.getcwd()
        self.folder = os.path.normpath(os.path.join(here, data.get("root") or "."))
        self.app = data["app"]
        self.slots = {s["id"]: dict(s) for s in data["slots"]}
        self.order = [s["id"] for s in data["slots"]]

    def __contains__(self, sid):
        return sid in self.slots

    def slot(self, sid):
        try:
            return self.slots[sid]
        except KeyError:
            raise KeyError("no slot %r in %s" % (sid, self.path or self.app)) from None

    def _abs(self, p):
        return os.path.normpath(os.path.join(self.folder, os.path.expanduser(p)))

    def resolve(self, sid, size=None, tint=None):
        s = self.slot(sid)
        size = size or max(s["sizes"])
        user = user_choices().get(sid)
        if user:                                          # 0.2.4: the user's own picture first
            utint = user.get("tint", s.get("tint", False)) if tint is None else tint
            for cand in source_candidates(user["source"]):
                p = find_in_source(cand, size, utint)
                if p:
                    return Resolved(sid, "file", "user", path=p, tint=utint, size=size)
        tint = s.get("tint", False) if tint is None else tint
        if s.get("source"):
            for cand in source_candidates(s["source"]):
                p = find_in_source(cand, size, tint)
                if p:
                    return Resolved(sid, "file", "source", path=p, tint=tint, size=size)
        cur = s.get("current")
        if cur:
            r = self._draw(sid, cur, size, tint, "current")
            if r:
                return r
        fb = s.get("fallback")
        if fb:
            r = self._draw(sid, fb, size, tint, "fallback")
            if r:
                return r
        return Resolved(sid, "none", None, tint=tint, size=size)

    def _draw(self, sid, ref, size, tint, step):
        if ref.startswith("theme:"):
            return Resolved(sid, "theme", step, name=ref[6:], tint=tint, size=size)
        m = _GLYPH.match(ref)
        if m:
            from nfua_common import fonts
            r = fonts.resolve("symbol")
            if r["how"] == "chosen":
                return Resolved(sid, "glyph", step, family=r["family"], codepoint=int(m.group(1), 16),
                                tint=True, size=size)
            return None
        if ref.startswith("fluent:"):
            cp = fluent_codepoint(ref[7:], size)
            if cp is None:
                return None
            font, _map = fluent_files()
            return Resolved(sid, "glyph", step, family=FLUENT_FAMILY, codepoint=cp, font_file=font,
                            name=ref[7:], tint=True, size=size)
        p = self._abs(ref)
        if os.path.isfile(p):
            return Resolved(sid, "file", step, path=p, tint=tint, size=size)
        if os.path.isdir(p) or os.path.isdir(os.path.dirname(p)):    # a folder, or "<set folder>/<name>" (0.2.11)
            found = find_in_source(p, size, tint)
            if found:
                return Resolved(sid, "file", step, path=found, tint=tint, size=size)
        return None

    def rows(self, user=None):
        """The slots as rows (FIELDS), plus "user": the user's source or None (0.2.4)."""
        user = user_choices() if user is None else user
        return [dict({k: self.slots[i].get(k) for k in FIELDS}, user=(user.get(i) or {}).get("source"))
                for i in self.order]


def load(path):
    with open(path, encoding="utf-8") as f:
        try:
            data = json.load(f)
        except ValueError as e:
            raise ManifestError("%s: not JSON (%s)" % (path, e)) from None
    return Manifest(data, path)


_shared = None


def shared():
    """The library's shared manifest (symbol glyphs and other slots of many apps)."""
    global _shared
    if _shared is None:
        _shared = load(SHARED_FILE)
    return _shared


def resolve(sid, size=None, tint=None, manifest=None):
    """A slot of MANIFEST (default: the shared one)."""
    return (manifest or shared()).resolve(sid, size, tint)


ENV_ROOTS = "NFUA_ASSETS_DIR"


def source_roots(environ=None):
    """The folders a relative source is looked up in, in order (see the module text)."""
    env = os.environ if environ is None else environ
    from nfua_common import paths
    out = [p for p in (env.get(ENV_ROOTS) or "").split(os.pathsep) if p]
    out += [paths.data_dir("assets", environ=env), "/usr/local/share/nfua/assets", "/usr/share/nfua/assets"]
    return [os.path.expanduser(p) for p in out]


def source_candidates(source, environ=None):
    """The full paths a source may stand for: itself when absolute, else one per root."""
    s = os.path.expanduser(source)
    if os.path.isabs(s):
        return [s]
    return [os.path.join(r, s) for r in source_roots(environ)]


def look_colour(colour=None, which="apps"):
    """"#rrggbb" for a look colour: None = the text colour of the mode in force, a role name of
    nfua_common.theme.named() (text, accent, dim_text, ...), or a colour as it is."""
    from nfua_common import theme
    named = theme.named(which=which)
    if colour is None:
        return named["text"]
    return named.get(colour, colour)


def tinted_svg(path, colour):
    """The bytes of a `currentColor` SVG with COLOUR written in (any look colour; see look_colour)."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    return text.replace("currentColor", look_colour(colour)).encode("utf-8")


def find_in_source(source, size, tint=False):
    """The picture file for SIZE in a source: a file, or "<folder>/<name>" (concept-set layout
    or a plain folder; see the module text), or None."""
    if os.path.isfile(source):
        return source
    folder, name = os.path.dirname(source), os.path.basename(source)
    if not name or not os.path.isdir(folder):
        return None
    cands = []
    if tint:
        cands.append(os.path.join(folder, "svg-tintable", name + ".svg"))
    cands.append(os.path.join(folder, "png-full", "%s_%d.png" % (name, size)))
    cands.append(os.path.join(folder, "svg", name + ".svg"))
    cands += [os.path.join(folder, name + ".svg"), os.path.join(folder, "%s_%d.png" % (name, size)),
              os.path.join(folder, "%s-%d.png" % (name, size))]
    bigger = sorted(z for z in PNG_SIZES if z >= size) + sorted((z for z in PNG_SIZES if z < size), reverse=True)
    for z in bigger:                      # nearest PNG, larger first (scaled down is sharper than up)
        cands.append(os.path.join(folder, "png-full", "%s_%d.png" % (name, z)))
        cands.append(os.path.join(folder, "%s_%d.png" % (name, z)))
    cands += [os.path.join(folder, "png-256", name + "-256.png"), os.path.join(folder, "png-32", name + "-32.png"),
              os.path.join(folder, name + ".png")]
    for c in cands:
        if os.path.isfile(c):
            return c
    return None


# ----------------------------------------------------------------------------- Fluent fallback
def fluent_files():
    """(font file, name map file) of Fluent UI System Icons, or (None, None) when they are missing.
    ONLY the library's own data/fluent/ folder (SOURCE.txt there: origin, commit, sha256): the
    font is loaded into the drawing process from that file and never installed anywhere."""
    f, m = os.path.join(FLUENT_DIR, FLUENT_FONT), os.path.join(FLUENT_DIR, FLUENT_MAP)
    if os.path.isfile(f) and os.path.isfile(m):
        return f, m
    return None, None


_fluent = {}


def fluent_map():
    """{icon name: code point} from the Fluent map file ({} when it is not there)."""
    _font, m = fluent_files()
    if not m:
        return {}
    if _fluent.get("path") != m:
        try:
            with open(m, encoding="utf-8") as f:
                _fluent.update(path=m, map={k: int(v) for k, v in json.load(f).items()})
        except (OSError, ValueError, TypeError):
            _fluent.update(path=m, map={})
    return _fluent["map"]


def fluent_codepoint(name, size=None, style="regular"):
    """Code point of a Fluent icon: NAME may be the full key (ic_fluent_arrow_left_20_regular) or
    the bare name (arrow_left), then the drawn size nearest SIZE is taken (20 by default)."""
    mp = fluent_map()
    if not mp:
        return None
    if name in mp:
        return mp[name]
    rx = re.compile(r"^ic_fluent_%s_(\d+)_%s$" % (re.escape(name), re.escape(style)))
    have = sorted(int(m.group(1)) for m in (rx.match(k) for k in mp) if m)
    if not have:
        return None
    want = size or 20
    best = min(have, key=lambda z: (abs(z - want), -z))
    return mp.get("ic_fluent_%s_%d_%s" % (name, best, style))


# ----------------------------------------------------------------------------- checks
def check(path, known=None):
    """{"problems": [...], "warnings": [...], "counts": {...}} for a manifest file: schema, current
    files present, origins, and current files whose hash is a known third-party file (the brand
    data's sha256 list) while the origin does not say so."""
    out = {"problems": [], "warnings": [], "counts": {}}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        out["problems"].append("cannot read: %s" % e)
        return out
    out["problems"] = problems(data)
    if out["problems"]:
        return out
    m = Manifest(data, path)
    if known is None:
        from nfua_common import brand
        known = brand.load().sha256
    counts = {"slots": len(m.order)}
    for o in ORIGINS:
        counts[o] = 0
    counts["source set"] = 0
    for sid in m.order:
        s = m.slots[sid]
        counts[s["origin"]] += 1
        if s.get("source"):
            counts["source set"] += 1
        cur = s.get("current")
        if cur and not cur.startswith(("glyph:", "theme:")):
            p = m._abs(cur)
            files = [p] if os.path.isfile(p) else []
            if os.path.isdir(p):
                files = [os.path.join(p, n) for n in sorted(os.listdir(p)) if os.path.isfile(os.path.join(p, n))]
            elif not files:                           # "<folder>/<name>" (0.2.13): any size file or the SVG
                files = sorted({f for z in list(s["sizes"]) + list(PNG_SIZES)
                                for f in [find_in_source(p, z, s.get("tint", False))] if f})
            if not files:
                out["warnings"].append("%s: current file %s is missing" % (sid, cur))
            for fp in files:
                with open(fp, "rb") as f:
                    h = hashlib.sha256(f.read()).hexdigest()
                if h in known and s["origin"] != "microsoft":
                    out["warnings"].append("%s: %s is the known file %s: origin should be %r"
                                           % (sid, os.path.relpath(fp, m.folder), known[h], ORIGINS[1]))
        if s["origin"] == ORIGINS[1] and not s.get("fallback") and not s.get("source"):
            out["warnings"].append("%s: a third-party picture with neither a source nor a fallback" % sid)
    out["counts"] = counts
    return out



def _files_of(p):
    """The picture files a current / source path stands for (a file, or every file under a folder)."""
    if os.path.isfile(p):
        return [p]
    out = []
    if os.path.isdir(p):
        for d, dirs, names in os.walk(p):
            dirs.sort()
            out += [os.path.join(d, n) for n in sorted(names)]
    return out


def _free_problems(sid, s):
    """Why a Fluent-only slot (origin "free") cannot ship ([] = it can)."""
    font, mp = fluent_files()
    lic = [os.path.join(FLUENT_DIR, n) for n in ("LICENSE", "SOURCE.txt")]
    if not (font and mp) or not all(os.path.isfile(p) for p in lic):
        return ["%s: origin free but the Fluent font, its map, LICENSE or SOURCE.txt is missing in %s" % (sid, FLUENT_DIR)]
    name = (s.get("fallback") or "")[len("fluent:"):]
    if fluent_codepoint(name) is None:
        return ["%s: origin free but %r is not in the Fluent name map" % (sid, s.get("fallback"))]
    return []


def release_check(path, known=None, environ=None):
    """The release gate of phase 4b (0.2.10): {"problems": [...], "ok": bool, "counts": {...}}.
    A problem (each one fails the release): a slot whose origin is "microsoft" or "unknown";
    (0.2.13) a slot of origin "free" passes when its Fluent stand-in is carried with its licence
    (data/fluent/: font, name map, LICENSE, SOURCE.txt) and the name is in the map: MIT;
    a slot without a `source`; a source found under none of the source roots; any current or
    source picture whose sha256 is a known third-party file (brand data), whatever its origin.
    Plain `check()` stays report-only."""
    out = {"problems": [], "counts": {}}
    base = check(path, known)
    if base["problems"]:
        out["problems"] = list(base["problems"])
        out["ok"] = False
        return out
    m = Manifest(json.load(open(path, encoding="utf-8")), path)
    if known is None:
        from nfua_common import brand
        known = brand.load().sha256
    counts = {"slots": len(m.order), "ok": 0}
    for sid in m.order:
        s = m.slots[sid]
        bad = []
        if s["origin"] == "free":
            bad += _free_problems(sid, s)
            out["problems"] += bad
            counts["ok"] += not bad
            counts["free"] = counts.get("free", 0) + 1
            continue
        if s["origin"] != "ours":
            bad.append("%s: origin %r (a release needs \"ours\")" % (sid, s["origin"]))
        files = []
        if not s.get("source"):
            bad.append("%s: no source (a release needs the picture's source in a user set)" % sid)
        else:
            found = [c for c in source_candidates(s["source"], environ) if os.path.exists(c)]
            if not found:                                 # "<set>/<name>" (0.2.13): the picture files of that name
                for c in source_candidates(s["source"], environ):
                    hits = sorted({p for z in s["sizes"] for p in [find_in_source(c, z, s.get("tint", False))] if p})
                    if hits:
                        files += hits
                        break
            if not found and not files:
                bad.append("%s: source %r is not under any source root (%s)"
                           % (sid, s["source"], os.pathsep.join(source_roots(environ))))
            for c in found[:1]:
                files += _files_of(c)
        cur = s.get("current")
        if cur and not cur.startswith(("glyph:", "theme:", "fluent:")):
            files += _files_of(m._abs(cur))
        for fp in files:
            try:
                with open(fp, "rb") as f:
                    h = hashlib.sha256(f.read()).hexdigest()
            except OSError:
                continue
            if h in known:
                bad.append("%s: %s is the known third-party file %s" % (sid, fp, known[h]))
        out["problems"] += bad
        counts["ok"] += not bad
    out["counts"] = counts
    out["ok"] = not out["problems"]
    return out


# ----------------------------------------------------------------------------- the user's choices (0.2.4)
USER_ENV = "NFUA_ICONS_FILE"
USER_FORMAT = 1
_user_cache = {}
_user_watch = {"callbacks": [], "impl": None, "seen": None, "path": None}


def user_file(environ=None):
    """The user's icon choices: `$NFUA_ICONS_FILE`, else `paths.shell_file("icons.json")`
    (~/.config/nfua/shell/icons.json, next to theme.json and fonts.json)."""
    env = os.environ if environ is None else environ
    if env.get(USER_ENV):
        return os.path.abspath(os.path.expanduser(env[USER_ENV]))
    from nfua_common import paths
    return paths.shell_file("icons.json", environ=env)


def _user_signature(p):
    try:
        st = os.stat(p)
        return (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return None


def _user_entry_problem(sid, v):
    if not isinstance(sid, str) or not sid:
        return "a slot name is empty"
    if not isinstance(v, dict):
        return "%s: must be an object with \"source\"" % sid
    if not isinstance(v.get("source"), str) or not v["source"].strip():
        return "%s: \"source\" must be a non-empty text" % sid
    if "tint" in v and not isinstance(v["tint"], bool):
        return "%s: \"tint\" must be true or false" % sid
    return None


def _read_user(p):
    """(raw dict or None, choices, problems) of the file P."""
    if not os.path.exists(p):
        return None, {}, []
    try:
        with open(p, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError) as e:
        return None, {}, ["%s: not readable as JSON (%s); nothing chosen is used" % (p, e)]
    if not isinstance(raw, dict) or raw.get("format") != USER_FORMAT or not isinstance(raw.get("slots", {}), dict):
        return None, {}, ["%s: not an icon choices file of format %d; nothing chosen is used" % (p, USER_FORMAT)]
    choices, bad = {}, []
    for sid, v in raw.get("slots", {}).items():
        why = _user_entry_problem(sid, v)
        if why:
            bad.append(why + " (left out)")
            continue
        choices[sid] = {k: v[k] for k in ("source", "tint") if k in v}
    return raw, choices, bad


def _user_state(environ=None):
    p = user_file(environ)
    sig = _user_signature(p)
    hit = _user_cache.get(p)
    if hit is None or hit[0] != sig:
        hit = (sig,) + _read_user(p)
        _user_cache[p] = hit
    return hit


def user_choices(environ=None):
    """{slot: {"source": str, "tint"?: bool}} the user chose ({} without a file or with a broken
    one). Cached by the file's (mtime, size, inode): cheap enough for every resolve()."""
    return {k: dict(v) for k, v in _user_state(environ)[2].items()}


def user_problems(environ=None):
    """[] or plain sentences about what is wrong in the user's file."""
    return list(_user_state(environ)[3])


def write_user_choices(changes, environ=None):
    """Merge CHANGES ({slot: entry | None}; None = back to the manifest) into the file, all or
    nothing (ValueError names every bad entry, nothing is written). Unknown fields of the file
    and of an entry are kept. A broken file is NOT overwritten (ValueError). Returns the new
    choices."""
    from nfua_common import config
    bad = [why for sid, v in changes.items() if v is not None for why in [_user_entry_problem(sid, v)] if why]
    bad += ["a slot name must be a non-empty text" for sid in changes if not isinstance(sid, str) or not sid]
    if bad:
        raise ValueError("icon choices: " + "; ".join(sorted(set(bad))))
    p = user_file(environ)
    raw, _choices, problems_now = _read_user(p)
    if raw is None and problems_now:
        raise ValueError("icon choices: the file is broken, not overwritten: " + problems_now[0])
    raw = dict(raw or {"format": USER_FORMAT})
    raw["format"] = USER_FORMAT
    slots = dict(raw.get("slots") or {})
    for sid, v in changes.items():
        if v is None:
            slots.pop(sid, None)
        else:
            old = slots.get(sid) if isinstance(slots.get(sid), dict) else {}
            new = dict(old, **v)
            if "tint" not in v:
                new.pop("tint", None)                # an entry given without tint follows the slot
            slots[sid] = new
    raw["slots"] = dict(sorted(slots.items()))
    config.atomic_write(p, raw)
    _user_cache.pop(p, None)
    return user_choices(environ)


def set_user_choice(slot, source, tint=None, environ=None):
    entry = {"source": source}
    if tint is not None:
        entry["tint"] = tint
    return write_user_choices({slot: entry}, environ)


def clear_user_choice(slot, environ=None):
    return write_user_choices({slot: None}, environ)


def clear_user_choices(environ=None):
    """Every slot back to its manifest (the file's other fields are kept)."""
    chosen = user_choices(environ)
    return write_user_choices({sid: None for sid in chosen}, environ) if chosen else {}


def on_change(callback):
    """Call `callback()` (no arguments, main loop) soon after the user's icon choices changed;
    the contract of `theme.on_change` (Qt application or GLib; returns the remover;
    `off_change`; `rewatch()` after `$NFUA_ICONS_FILE` / `$XDG_CONFIG_HOME` changed). Re-resolve
    and redraw the slots in it."""
    if callback not in _user_watch["callbacks"]:
        _user_watch["callbacks"].append(callback)
    if _user_watch["impl"] is None:
        _user_watch["impl"] = _start_user_watch()
    elif _user_watch["path"] != user_file():
        rewatch()
    return lambda: off_change(callback)


def off_change(callback):
    if callback in _user_watch["callbacks"]:
        _user_watch["callbacks"].remove(callback)
    if not _user_watch["callbacks"] and _user_watch["impl"] is not None:
        stop, _user_watch["impl"] = _user_watch["impl"], None
        _user_watch["path"] = None
        stop()


def rewatch():
    if _user_watch["impl"] is None:
        return None
    if _user_watch["path"] != user_file():
        seen = _user_watch["seen"]
        stop, _user_watch["impl"] = _user_watch["impl"], None
        stop()
        _user_watch["impl"] = _start_user_watch()
        _user_watch["seen"] = seen
    _user_fire()
    return _user_watch["path"]


def _user_fire():
    now = _user_signature(user_file())
    if now == _user_watch["seen"]:
        return
    _user_watch["seen"] = now
    for cb in list(_user_watch["callbacks"]):
        try:
            cb()
        except Exception:
            import traceback
            traceback.print_exc()


def _start_user_watch():
    from nfua_common import theme
    p = user_file()
    folder = os.path.dirname(p)
    _user_watch["seen"] = _user_signature(p)
    _user_watch["path"] = p
    os.makedirs(folder, exist_ok=True)
    qtcore = sys.modules.get("PyQt6.QtCore")
    if qtcore is not None and qtcore.QCoreApplication.instance() is not None:
        return theme._QtModeWatch(qtcore, p, folder, fire=_user_fire).stop
    return theme._glib_watch(p, folder, _user_fire)


# ----------------------------------------------------------------------------- old code points (0.2.13)
CODEPOINTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "codepoints.txt")
_codes = None


def codepoints():
    """{code point: shared slot} of the old symbol-font glyphs (data/codepoints.txt)."""
    global _codes
    if _codes is None:
        out = {}
        with open(CODEPOINTS_FILE, encoding="utf-8") as f:
            for line in f:
                w = line.split("#", 1)[0].split()
                if len(w) == 2 and w[0].upper().startswith("U+"):
                    out[int(w[0][2:], 16)] = w[1]
        _codes = out
    return dict(_codes)


def slot_for_code(code):
    """The shared slot that replaces an old glyph: CODE as an int, a one-character text or
    "U+E70D"; None when there is none."""
    if isinstance(code, str):
        code = int(code[2:], 16) if code.upper().startswith("U+") else ord(code)
    return codepoints().get(code)


# ----------------------------------------------------------------------------- crisp small glyphs (0.2.14)
SNAP_BELOW = 24          # device pixels: below this, straight strokes are snapped to whole pixels
_SVG_NS = "http://www.w3.org/2000/svg"


def _num(v):
    return float(v)


def _fmt(v):
    return ("%.6f" % v).rstrip("0").rstrip(".")


def _round(v):
    import math
    return math.floor(v + 0.5)


def snap_svg(data, dev):
    """SVG bytes with their straight horizontal / vertical strokes moved onto whole device pixels
    for a picture drawn at DEV x DEV device pixels (the user's "snap them crisp", 2026-11-20):
    each straight segment of a line, polyline, polygon or stroked rect gets a whole-pixel width
    (at least 1) and a position that covers full pixels instead of a two-pixel grey band; the
    edges of a filled rect land on pixel edges. A coordinate value is snapped once and applied
    to every shape that uses it, so an arrow's head stays on its stem. Curves (path, circle) and
    diagonals keep their place. DEV >= SNAP_BELOW, or anything not understood: unchanged."""
    if dev >= SNAP_BELOW:
        return data
    import xml.etree.ElementTree as ET
    try:
        root = ET.fromstring(data)
        vb = [float(x) for x in root.get("viewBox", "").split()]
        k = dev / vb[2]
    except (ET.ParseError, ValueError, IndexError, ZeroDivisionError):
        return data
    if vb[0] or vb[1] or abs(vb[2] - vb[3]) > 1e-9:
        return data
    eps = 1e-6
    xs, ys, soft_x, soft_y = {}, {}, {}, {}

    def key(v):
        return round(v, 4)

    def line_at(v, w):              # centre of a W device px wide line nearest V (svg units)
        wd = max(1, _round(w * k))
        left = _round(v * k - wd / 2.0)
        return (left + wd / 2.0) / k, wd

    def edge(v):
        return _round(v * k) / k

    parents = {c: p for p in root.iter() for c in p}

    def inherited(el, attr, default):
        while el is not None:
            if el.get(attr) is not None:
                return el.get(attr)
            el = parents.get(el)
        return default

    shapes = []                     # (element, its stroke width) of the shapes with straight strokes
    for g in root.iter():
        tag = g.tag.split("}")[-1]
        if tag not in ("line", "polyline", "polygon", "rect"):
            continue
        w = _num(inherited(g, "stroke-width", "1"))
        stroked = inherited(g, "stroke", "none") != "none"
        fill = inherited(g, "fill", "black")
        if tag == "line":
            pts = [(_num(g.get("x1")), _num(g.get("y1"))), (_num(g.get("x2")), _num(g.get("y2")))]
        elif tag in ("polyline", "polygon"):
            pts = [tuple(float(c) for c in pair.split(",")) for pair in g.get("points").split()]
        else:
            x, y, rw, rh = (_num(g.get(a)) for a in ("x", "y", "width", "height"))
            pts = [(x, y), (x + rw, y), (x + rw, y + rh), (x, y + rh)]
        closed = tag in ("polygon", "rect")
        if tag == "rect" and not stroked and fill != "none":
            for v in (pts[0][0], pts[2][0]):
                xs.setdefault(key(v), edge(v))
            for v in (pts[0][1], pts[2][1]):
                ys.setdefault(key(v), edge(v))
            continue
        if not stroked:
            continue
        segs = list(zip(pts, pts[1:] + (pts[:1] if closed else [])))
        straight = False
        for (x1, y1), (x2, y2) in segs:
            if abs(x1 - x2) < eps and abs(y1 - y2) > eps:
                straight = True
                xs.setdefault(key(x1), line_at(x1, w)[0])
                for v in (y1, y2):
                    soft_y.setdefault(key(v), edge(v))
            elif abs(y1 - y2) < eps and abs(x1 - x2) > eps:
                straight = True
                ys.setdefault(key(y1), line_at(y1, w)[0])
                for v in (x1, x2):
                    soft_x.setdefault(key(v), edge(v))
        if straight:
            shapes.append((g, w))
    if not xs and not ys:
        return data
    for kk, v in soft_x.items():
        xs.setdefault(kk, v)
    for kk, v in soft_y.items():
        ys.setdefault(kk, v)
    fx = lambda v: xs.get(key(v), v)      # noqa: E731
    fy = lambda v: ys.get(key(v), v)      # noqa: E731
    snapped = {id(g) for g, _w in shapes}
    for g in root.iter():
        tag = g.tag.split("}")[-1]
        if tag in ("line", "polyline", "polygon") and id(g) not in snapped:
            # a diagonal-only shape (an arrow head) moves as a whole with the line it touches
            if tag == "line":
                pts = [(_num(g.get("x1")), _num(g.get("y1"))), (_num(g.get("x2")), _num(g.get("y2")))]
            else:
                pts = [tuple(float(c) for c in pair.split(",")) for pair in g.get("points").split()]
            dx = next((fx(x) - x for x, _y in pts if key(x) in xs), 0.0)
            dy = next((fy(y) - y for _x, y in pts if key(y) in ys), 0.0)
            pts = [(x + dx, y + dy) for x, y in pts]
            if tag == "line":
                for a, v in zip(("x1", "y1", "x2", "y2"), (pts[0][0], pts[0][1], pts[1][0], pts[1][1])):
                    g.set(a, _fmt(v))
            else:
                g.set("points", " ".join("%s,%s" % (_fmt(x), _fmt(y)) for x, y in pts))
            continue
        if tag == "line":
            for a, f in (("x1", fx), ("x2", fx), ("y1", fy), ("y2", fy)):
                g.set(a, _fmt(f(_num(g.get(a)))))
        elif tag in ("polyline", "polygon"):
            pts = [tuple(float(c) for c in pair.split(",")) for pair in g.get("points").split()]
            g.set("points", " ".join("%s,%s" % (_fmt(fx(x)), _fmt(fy(y))) for x, y in pts))
        elif tag == "rect":
            x, y, rw, rh = (_num(g.get(a)) for a in ("x", "y", "width", "height"))
            x2, y2 = fx(x + rw), fy(y + rh)
            nx, ny = fx(x), fy(y)
            g.set("x", _fmt(nx)), g.set("y", _fmt(ny))
            g.set("width", _fmt(max(x2 - nx, 1.0 / k))), g.set("height", _fmt(max(y2 - ny, 1.0 / k)))
    for g, w in shapes:
        g.set("stroke-width", _fmt(max(1, _round(w * k)) / k))
    ET.register_namespace("", _SVG_NS)
    return ET.tostring(root)


# ----------------------------------------------------------------------------- launcher icons (0.2.12)
def install_launcher_icon(app_or_slot, icon_name, manifest=None, sizes=None, plan=False):
    """APP's launcher slot rendered into hicolor as ICON_NAME (nfua_common.launchers)."""
    from nfua_common import launchers
    return launchers.install_launcher_icon(app_or_slot, icon_name, manifest, sizes, plan)


def refresh_launcher_icons(apps=None, plan=False):
    """Every found app's launcher icons (or APPS) in line with icons.json; {"changed": N, ...}."""
    from nfua_common import launchers
    return launchers.refresh_launcher_icons(apps, plan)


def undo_launcher_icons(apps=None, plan=False):
    """The launcher icon files as they were before the first refresh / install."""
    from nfua_common import launchers
    return launchers.undo_launcher_icons(apps, plan)


def table_text(m):
    rows = [("slot", "where", "sizes", "current", "origin", "source", "user")]
    for r in m.rows():
        rows.append((r["id"], r["where"], ",".join(str(z) for z in r["sizes"]), r["current"] or "-",
                     r["origin"], r["source"] or "-", r["user"] or "-"))
    w = [max(len(str(r[i])) for r in rows) for i in range(len(rows[0]))]
    return "\n".join("  ".join(str(c).ljust(w[i]) for i, c in enumerate(r)).rstrip() for r in rows)


def main(argv):
    if argv and argv[0] in ("--refresh-launchers", "--undo-launchers"):
        from nfua_common import launchers
        return launchers.main(argv)
    if len(argv) >= 2 and argv[0] == "--list":
        m = load(argv[1])
        print(json.dumps(m.rows(), indent=1) if "--json" in argv else table_text(m))
        return 0
    if len(argv) >= 2 and argv[0] == "--check" and "--release" in argv:
        res = release_check([a for a in argv[1:] if a != "--release"][0])
        print(json.dumps(res, indent=1))
        return 0 if res["ok"] else 1
    if len(argv) >= 2 and argv[0] == "--check":
        res = check(argv[1])
        print(json.dumps(res, indent=1))
        return 1 if res["problems"] else 0
    if len(argv) >= 3 and argv[0] == "--resolve":
        m = load(argv[1]) if argv[1] != "shared" else shared()
        size = int(argv[3]) if len(argv) > 3 else None
        print(json.dumps(m.resolve(argv[2], size).as_dict(), indent=1))
        return 0
    print(__doc__.strip().split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
