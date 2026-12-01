"""The page list for other programs (`nfua-settings --list-pages --json`; the Search app reads it
so it keeps no copy of the names). No Qt: only the page data in pages/*.py is read; no value is
read and nothing is written.

One entry per page, in home-page order, then the classic windows:
    {"name", "title", "group", "aliases": [...], "keywords": "...", "exec": [...], "kind"}
The classic windows and the Control Panel items also carry "icon": their icon theme name (protocol P2, Wave B2
M-46: the item's own picture, nfua-settings-cp-<name> as install.py puts it in hicolor, or the app's own icon),
and "icon_file": a 48 px picture file of it when there is one (for a reader that does not find the name yet).
Pages carry no icon (the reader shows the Settings icon).
`name` opens with `nfua-settings --page NAME` (so do the aliases); `exec` is that command as an
argument list. `keywords` = lower-case words, each once: the page's own keywords, then the titles
and keywords of its controls (headers, switches, lists, buttons, links; not the long notes).
"""
import re

BIN = "nfua-settings"

# The classic windows are not pages of the main window; `--page <name>` starts them all the same.
CLASSIC = [
    {"name": "system-classic", "title": "System", "group": "Control Panel",
     "aliases": ["sysdm.cpl", "control-system"], "flag": "--system", "icon": "nfua-settings-system",
     "keywords": "system control panel view basic information about your computer windows edition processor "
                 "installed memory ram system type computer name domain workgroup activation machine id "
                 "device manager remote settings system protection advanced system settings properties"},
    {"name": "mouse-properties", "title": "Mouse Properties", "group": "Control Panel",
     "aliases": ["main.cpl", "control-mouse"], "flag": "--mouse", "icon": "nfua-settings-mouse",
     "keywords": "mouse properties control panel buttons button configuration switch primary and secondary "
                 "double-click speed pointers scheme cursor theme pointer size pointer options motion select a "
                 "pointer speed enhance pointer precision acceleration snap to visibility pointer trails hide "
                 "pointer while typing show location ctrl wheel vertical scrolling lines one screen at a time "
                 "horizontal scrolling hardware devices"},
]

_WORD = re.compile(r"[0-9a-z][0-9a-z+&'./-]*")


def words(*texts):
    """Lower-case words of the texts, each once, in first-seen order."""
    seen, out = set(), []
    for t in texts:
        for w in _WORD.findall((t or "").lower()):
            w = w.rstrip(".'/-&")
            if w and w not in seen:
                seen.add(w)
                out.append(w)
    return " ".join(out)


CLASSIC.append(
    {"name": "control", "title": "Control Panel", "group": "Control Panel",
     "aliases": ["control-panel", "all-control-panel-items", "control.exe", "controlpanel"], "flag": "--control",
     "icon": "nfua-settings-control",
     "keywords": "control panel all control panel items adjust your computer's settings view by category large icons "
                 "small icons windows tools administrative tools"})


def control_items():
    """One entry per Control Panel item with a working program here (cpitems.py): name cpl-ID."""
    import cpitems
    taken = {a for c in CLASSIC for a in [c["name"]] + c["aliases"]}
    out = []
    for iid, title, icon, _cat, _cmd, tasks, extra, names in cpitems.shown_items():
        out.append({"name": "cpl-" + iid, "title": title, "group": "Control Panel",
                    "aliases": [n for n in names if n not in taken], "flag": "--control-item", "item": iid,
                    "icon": cpitems.theme_icon(icon), "icon_file": cpitems.icon_file(icon),
                    "keywords": " ".join([title, extra, "control panel"] + [t for t, _c in tasks])})
    return out


def classic(name):
    """The classic window or Control Panel item entry for a --page name or alias, else None."""
    name = (name or "").strip().lower()
    for c in CLASSIC + control_items():
        if name == c["name"] or name in c["aliases"]:
            return c
    return None


def entries(registry):
    out = []
    for c in registry.categories:
        for p in c.pages:
            texts = [p.keywords]
            try:
                items = p.build()
            except Exception:
                items = []
            for it in items:
                if it.kind != "note":
                    texts += [it.label, it.keywords]
            out.append({"name": p.id, "title": p.title, "group": c.title, "aliases": list(p.aliases),
                        "keywords": words(*texts), "exec": [BIN, "--page", p.id], "kind": "page"})
    for c in CLASSIC:
        out.append(_with_icon({"name": c["name"], "title": c["title"], "group": c["group"], "aliases": list(c["aliases"]),
                               "keywords": words(c["keywords"]), "exec": [BIN, c["flag"]], "kind": "classic"}, c))
    for c in control_items():
        out.append(_with_icon({"name": c["name"], "title": c["title"], "group": c["group"], "aliases": list(c["aliases"]),
                               "keywords": words(c["keywords"]), "exec": [BIN, "--control", "--item", c["item"]],
                               "kind": "control-item"}, c))
    return out


def _classic_file(name):
    """The 48 px picture of a classic window's own launcher icon (the files install.py puts in hicolor)."""
    import os
    import appicon
    here = os.path.dirname(os.path.realpath(__file__))
    if name == "control":
        f = os.path.join(here, "assets", "cpicons", "control-48.png")
        return f if os.path.isfile(f) else None
    pic = {"system-classic": appicon.SYSTEM, "mouse-properties": appicon.MOUSE}.get(name)
    return appicon.path(48, pic) if pic and appicon.files(pic) else None


def _with_icon(entry, c):
    """P2: "icon" (theme name) and, when there is one, "icon_file"."""
    entry["icon"] = c["icon"]
    f = c["icon_file"] if "icon_file" in c else _classic_file(c["name"])
    if f:
        entry["icon_file"] = f
    return entry
