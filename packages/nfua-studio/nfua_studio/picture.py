"""A picture the user picks for a slot: which icon it is, how well it fits, and where it is kept.

    locate(path)            -> Icon(folder, name, layout): the icon a picked file belongs to
    Icon.files()            every form of that icon (SVG, tintable SVG, PNG per size)
    inspect(path)           facts about one picture file (needs Qt for PNG / SVG pixels)
    check(icon, sizes, tint)   [(level, text)]: "error" (cannot be used), "warn", "ok"
    adopt(icon, slot_id)    the source text to save: a set under an installed source root is
                            named in place; anything else is COPIED into the Studio's own store
                            (~/.local/share/nfua/studio/icons/<slot>/<n>/), never moved or edited

Layouts understood (the library's lookup reads the same): an icon set
`<set>/{svg,svg-tintable,png-full,png-256,png-32}/<name>...`, or a plain folder
`<name>.svg`, `<name>_<size>.png`, `<name>-<size>.png`, `<name>.png`.
"""
import os
import re
import shutil
import time
import xml.etree.ElementTree as ET

from nfua_common import assets, paths

from . import SHORT

KINDS = ("svg", "png")
SET_SUBS = ("svg", "svg-tintable", "png-full", "png-256", "png-32")
MAX_SVG = 2 * 1024 * 1024
MAX_PNG = 16 * 1024 * 1024
_SIZED = re.compile(r"^(.*?)[_-](\d{1,4})$")


class Icon:
    """One icon: FOLDER + NAME (+ the layout: "set" or "plain")."""

    def __init__(self, folder, name, layout="plain"):
        self.folder, self.name, self.layout = os.path.abspath(folder), name, layout

    @property
    def source_path(self):
        return os.path.join(self.folder, self.name)

    def files(self):
        """[(kind, size or None, path)]: svg / svg-tintable (size None) and png (its size)."""
        out = []
        if self.layout == "set":
            for sub in SET_SUBS:
                d = os.path.join(self.folder, sub)
                if not os.path.isdir(d):
                    continue
                for f in sorted(os.listdir(d)):
                    p = os.path.join(d, f)
                    k = _form(f, self.name)
                    if k and os.path.isfile(p):
                        out.append((sub if k[0] == "svg" else "png", k[1], p))
        else:
            try:
                names = sorted(os.listdir(self.folder))
            except OSError:
                names = []
            for f in names:
                p = os.path.join(self.folder, f)
                k = _form(f, self.name)
                if k and os.path.isfile(p):
                    out.append((k[0], k[1], p))
        return out

    def __repr__(self):
        return "Icon(%r, %r, %r)" % (self.folder, self.name, self.layout)


def _form(fname, name):
    """("svg", None) / ("png", size or None) when FNAME is a form of icon NAME, else None."""
    base, ext = os.path.splitext(fname)
    ext = ext.lower()[1:]
    if ext not in KINDS:
        return None
    if base == name:
        return (ext, None)
    m = _SIZED.match(base)
    if m and m.group(1) == name and ext == "png":
        return ("png", int(m.group(2)))
    return None


def locate(path):
    """The Icon a picked file (or a folder + name) belongs to."""
    path = os.path.abspath(os.path.expanduser(path))
    folder, fname = os.path.dirname(path), os.path.basename(path)
    base, _ext = os.path.splitext(fname)
    m = _SIZED.match(base)
    name = m.group(1) if (m and fname.lower().endswith(".png")) else base
    if os.path.basename(folder) in SET_SUBS:
        return Icon(os.path.dirname(folder), name, "set")
    return Icon(folder, name, "plain")


def icons_in(folder):
    """Every icon of a folder (a set or a plain folder), sorted by name: [Icon]."""
    folder = os.path.abspath(os.path.expanduser(folder))
    seen, out = set(), []
    is_set = any(os.path.isdir(os.path.join(folder, s)) for s in SET_SUBS)
    if is_set:
        for sub in SET_SUBS:
            d = os.path.join(folder, sub)
            for f in (sorted(os.listdir(d)) if os.path.isdir(d) else []):
                ic = locate(os.path.join(d, f))
                if os.path.splitext(f)[1].lower()[1:] in KINDS and ic.name not in seen:
                    seen.add(ic.name)
                    out.append(Icon(folder, ic.name, "set"))
    else:
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            names = []
        for f in names:
            if os.path.splitext(f)[1].lower()[1:] in KINDS and os.path.isfile(os.path.join(folder, f)):
                ic = locate(os.path.join(folder, f))
                if ic.name not in seen:
                    seen.add(ic.name)
                    out.append(ic)
    out.sort(key=lambda i: i.name.lower())
    return out


# ----------------------------------------------------------------------------- one file
def svg_facts(path):
    """{"ok", "why", "square", "viewbox", "current_colour", "raster", "script"} of an SVG file."""
    out = {"ok": False, "why": "", "square": None, "viewbox": False, "current_colour": False,
           "raster": False, "script": False}
    try:
        if os.path.getsize(path) > MAX_SVG:
            out["why"] = "the SVG file is larger than 2 MB"
            return out
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        out["why"] = "cannot be read (%s)" % e.strerror
        return out
    if b"<!ENTITY" in data:
        out["why"] = "the SVG declares entities (not accepted)"
        return out
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        out["why"] = "not a valid SVG (%s)" % e
        return out
    if not root.tag.endswith("svg"):
        out["why"] = "not an SVG picture"
        return out
    out["ok"] = True
    vb = (root.get("viewBox") or "").replace(",", " ").split()
    w = h = None
    if len(vb) == 4:
        try:
            w, h = float(vb[2]), float(vb[3])
            out["viewbox"] = True
        except ValueError:
            pass
    if w is None:
        try:
            w = float(re.sub(r"[a-z%]+$", "", root.get("width") or ""))
            h = float(re.sub(r"[a-z%]+$", "", root.get("height") or ""))
        except ValueError:
            w = h = None
    if w and h:
        out["square"] = abs(w - h) <= 0.01 * max(w, h)
    text = data.decode("utf-8", "replace")
    out["current_colour"] = "currentColor" in text
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "script" or any(k.lower().startswith("on") for k in el.attrib):
            out["script"] = True
        if tag == "image":
            out["raster"] = True
    return out


def pixel_facts(img):
    """{"width", "height", "alpha", "opaque_corners", "empty", "margin", "one_colour"} of a QImage."""
    from PyQt6.QtGui import QImage
    im = img.convertToFormat(QImage.Format.Format_ARGB32)
    w, h = im.width(), im.height()
    bits = im.constBits()
    bits.setsize(im.sizeInBytes())
    raw = bytes(bits)
    stride = im.bytesPerLine()
    alpha = [raw[y * stride + 3:y * stride + 4 * w:4] for y in range(h)]
    has_alpha = im.hasAlphaChannel() and any(min(row) < 250 for row in alpha if row)
    corners = [alpha[0][0], alpha[0][w - 1], alpha[h - 1][0], alpha[h - 1][w - 1]] if w and h else []
    top = next((y for y in range(h) if max(alpha[y]) > 16), None)
    out = {"width": w, "height": h, "alpha": has_alpha, "opaque_corners": sum(1 for c in corners if c > 200),
           "empty": top is None, "margin": None, "one_colour": None}
    if top is None:
        return out
    bottom = next(y for y in range(h - 1, -1, -1) if max(alpha[y]) > 16)
    cols = [x for x in range(w) if any(alpha[y][x] > 16 for y in range(top, bottom + 1))]
    left, right = cols[0], cols[-1]
    out["margin"] = min(left, top, w - 1 - right, h - 1 - bottom) / float(max(w, h))
    # one colour: every clearly drawn pixel close to their mean colour (sampled on a small copy)
    small = im if max(w, h) <= 64 else im.scaled(64, 64)
    small = small.convertToFormat(QImage.Format.Format_ARGB32)
    sb = small.constBits()
    sb.setsize(small.sizeInBytes())
    sraw = bytes(sb)
    px = []
    for y in range(small.height()):
        row = sraw[y * small.bytesPerLine():y * small.bytesPerLine() + 4 * small.width()]
        for x in range(0, len(row), 4):
            if row[x + 3] > 160:
                px.append((row[x + 2], row[x + 1], row[x]))
    if px:
        mean = [sum(c[i] for c in px) / len(px) for i in range(3)]
        far = sum(1 for c in px if max(abs(c[i] - mean[i]) for i in range(3)) > 48)
        out["one_colour"] = far <= 0.03 * len(px)
    return out


def inspect(path):
    """Facts about one picture file: {"kind", "ok", "why", ...svg_facts / pixel_facts}."""
    ext = os.path.splitext(path)[1].lower()[1:]
    if ext == "svg":
        f = svg_facts(path)
        f["kind"] = "svg"
        if f["ok"] and not f["script"]:
            img = render(path, 64)
            if img is None or img.isNull():
                f.update(ok=False, why="the SVG draws nothing that can be read")
            else:
                px = pixel_facts(img)
                f.update(empty=px["empty"], margin=px["margin"], one_colour=px["one_colour"],
                         opaque_corners=px["opaque_corners"])
        return f
    if ext == "png":
        out = {"kind": "png", "ok": False, "why": ""}
        try:
            if os.path.getsize(path) > MAX_PNG:
                out["why"] = "the PNG file is larger than 16 MB"
                return out
        except OSError as e:
            out["why"] = "cannot be read (%s)" % e.strerror
            return out
        from PyQt6.QtGui import QImage
        img = QImage(path)
        if img.isNull():
            out["why"] = "not a PNG picture that can be read"
            return out
        out.update(pixel_facts(img))
        out["ok"] = True
        out["square"] = out["width"] == out["height"]
        return out
    return {"kind": ext, "ok": False, "why": "only SVG and PNG pictures are used (this is .%s)" % (ext or "?")}


def render(path, dev):
    """A QImage of DEV x DEV device pixels of a picture file (None when it cannot be drawn)."""
    from PyQt6.QtCore import QSize
    from PyQt6.QtGui import QImageReader
    r = QImageReader(path)
    if path.lower().endswith(".svg"):
        r.setScaledSize(QSize(dev, dev))
    img = r.read()
    return None if img.isNull() else img


# ----------------------------------------------------------------------------- the whole icon
def device_sizes(sizes):
    """Every device pixel size a slot is drawn at: its sizes at 100 % and at 200 %."""
    return sorted(set(int(z) for z in sizes) | set(int(z) * 2 for z in sizes))


def check(icon, sizes, tint):
    """[(level, text)] for using ICON in a slot of SIZES (logical) that is tinted or not.
    level: "error" = cannot be used; "warn" = works, but not at its best; "ok" = a good point."""
    files = icon.files()
    msgs = []
    if not files:
        return [("error", "No SVG or PNG picture named %r was found there." % icon.name)]
    need = device_sizes(sizes)
    svgs = [p for k, _z, p in files if k in ("svg", "svg-tintable")]
    pngs = sorted(((z, p) for k, z, p in files if k == "png"), key=lambda t: (t[0] or 0))
    facts = {}
    for _k, _z, p in files:
        facts[p] = inspect(p)
    bad = [(p, f) for p, f in facts.items() if not f["ok"]]
    for p, f in bad:
        msgs.append(("error", "%s: %s." % (os.path.basename(p), f["why"])))
    good = {p: f for p, f in facts.items() if f["ok"]}
    for p, f in good.items():
        if f.get("script"):
            msgs.append(("error", "%s contains a script or event handler: not accepted." % os.path.basename(p)))
        if f.get("empty"):
            msgs.append(("error", "%s is fully transparent: it would draw nothing." % os.path.basename(p)))
    if any(m[0] == "error" for m in msgs) and not any(f.get("ok") and not f.get("empty") for f in good.values()):
        return msgs
    good_svg = [p for p in svgs if p in good]
    good_png = [(z, p) for z, p in pngs if p in good]
    if good_svg:
        msgs.append(("ok", "SVG: sharp at every size (%s px)." % ", ".join(str(z) for z in need)))
        f = good[good_svg[0]]
        if not f.get("viewbox"):
            msgs.append(("warn", "The SVG has no viewBox: some sizes may be cut or shifted."))
        if f.get("raster"):
            msgs.append(("warn", "The SVG holds a bitmap inside: it gets blurry when drawn large."))
    else:
        real = {}
        for z, p in good_png:
            real[p] = good[p]["width"]
        biggest = max(real.values()) if real else 0
        have = sorted(set(real.values()))
        missing = [z for z in need if z not in have]
        if biggest < max(need):
            msgs.append(("warn", "The largest PNG is %d px but this place draws up to %d px (200 %% scale): "
                                 "it gets blurry. Add an SVG or a PNG of at least %d px."
                         % (biggest, max(need), max(need))))
        if missing:
            msgs.append(("warn", "No PNG made for %s px: those sizes are scaled from another size "
                                 "(small icons look sharpest when drawn for their size)."
                         % ", ".join(str(z) for z in missing)))
        else:
            msgs.append(("ok", "A PNG for every size drawn (%s px)." % ", ".join(str(z) for z in need)))
    first = good[good_svg[0]] if good_svg else (good[good_png[-1][1]] if good_png else None)
    if first:
        sq = first.get("square")
        if sq is False:
            msgs.append(("warn", "The picture is not square: it is drawn fitted into a square, with empty bands."))
        for _z, p in good_png:
            if good[p].get("width") != good[p].get("height"):
                msgs.append(("warn", "%s is not square (%d x %d)." % (os.path.basename(p), good[p]["width"], good[p]["height"])))
                break
        if first.get("opaque_corners", 0) >= 3 or (first["kind"] == "png" and not first.get("alpha")):
            msgs.append(("warn", "The background is not transparent: it shows as a box on light and dark."))
        mg = first.get("margin")
        if mg is not None:
            if mg <= 0.0:
                msgs.append(("warn", "The drawing touches the edge: it looks bigger than the icons next to it "
                                     "(leave about 1 px at 16 px, about 6 %)."))
            elif mg > 0.25:
                msgs.append(("warn", "Much empty edge (%d %%): it looks small next to other icons." % round(mg * 100)))
            else:
                msgs.append(("ok", "Margin %d %% (about 6 %% is the house size)." % round(mg * 100)))
        one = first.get("one_colour")
        if tint and one is False:
            msgs.append(("warn", "This place recolours its icon to the text colour, so a colour picture "
                                 "turns into a one-colour shape. Untick \"Recolour\" to keep its colours."))
        elif tint and one:
            msgs.append(("ok", "One colour: it is recoloured to match light and dark."))
        if not tint and good_svg and good[good_svg[0]].get("current_colour"):
            msgs.append(("warn", "The SVG uses currentColor but this place does not recolour: it draws "
                                 "black. Tick \"Recolour\" or give it fixed colours."))
    return msgs


def worst(msgs):
    levels = [m[0] for m in msgs]
    return "error" if "error" in levels else ("warn" if "warn" in levels else "ok")


# ----------------------------------------------------------------------------- keeping it
def store_dir(environ=None):
    return paths.data_dir(SHORT, "icons", environ=environ)


def stable_roots(environ=None):
    """Installed source roots (not $NFUA_ASSETS_DIR, which is only set while choosing)."""
    env = os.environ if environ is None else environ
    temp = [p for p in (env.get(assets.ENV_ROOTS) or "").split(os.pathsep) if p]
    return [r for r in assets.source_roots(env) if r not in temp]


def _under(path, root):
    try:
        rp, rr = os.path.realpath(path), os.path.realpath(root)
    except OSError:
        return False
    return rp == rr or rp.startswith(rr.rstrip(os.sep) + os.sep)


def adopt(icon, slot_id, environ=None, now=None):
    """The source text to save for ICON: named in place when it sits in an installed source
    root (or the Studio's store already), else its forms are COPIED into a new folder of the
    store. Returns (source, copied files)."""
    store = store_dir(environ)
    if _under(icon.folder, store):
        return icon.source_path, []
    for root in stable_roots(environ):
        if os.path.isdir(root) and _under(icon.folder, root):
            rel = os.path.relpath(os.path.realpath(icon.source_path), os.path.realpath(root))
            return rel, []
    safe = re.sub(r"[^a-z0-9._-]", "_", slot_id.lower())
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    dest = os.path.join(store, safe, stamp)
    n = 1
    while os.path.exists(dest):
        n += 1
        dest = os.path.join(store, safe, "%s-%d" % (stamp, n))
    copied = []
    for kind, _z, p in icon.files():
        sub = kind if (icon.layout == "set") else ""
        if icon.layout == "set" and kind == "png":
            sub = os.path.basename(os.path.dirname(p))
        target = os.path.join(dest, sub, os.path.basename(p))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(p, target)
        copied.append(target)
    return os.path.join(dest, icon.name), copied
