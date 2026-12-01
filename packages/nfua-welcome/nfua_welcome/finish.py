"""What Finish does: the three steps in order, each one only when it was not skipped.

A choice: {"keyboard": {...} | None, "look": {...} | None, "extras": [ids] | None}
(None = skipped). `plan(choice)` is the dry run (`--plan`, the "What Finish will do" view);
`run(choice)` does it (gated) and writes the marker.
"""
from . import extras, keyboard, marker, safety, studio

PARTS = ("keyboard", "look", "extras")


def normal(choice):
    c = dict(choice or {})
    out = {}
    out["keyboard"] = keyboard.normal(c["keyboard"]) if c.get("keyboard") else None
    out["look"] = studio.normal(c["look"]) if c.get("look") else None
    out["extras"] = extras.normal(c.get("extras")) or None
    return out


def plan(choice, kb_state=None):
    c = normal(choice)
    p = {"gate": safety.gate(), "marker": marker.path(), "parts": {}}
    p["parts"]["keyboard"] = keyboard.plan(c["keyboard"], kb_state) if c["keyboard"] else {"skipped": True}
    p["parts"]["look"] = studio.plan(c["look"]) if c["look"] else {"skipped": True}
    if c["extras"]:
        ex = extras.plan(c["extras"])
        ex["opens"] = extras.launch_argv(c["extras"])
        ex["ids"] = c["extras"]
        hk = extras.plan_speech_hotkeys(c["extras"], catalog=extras.now())
        if hk:
            ex["speech_hotkeys"] = hk
        p["parts"]["extras"] = ex
    else:
        p["parts"]["extras"] = {"skipped": True}
    return p


def text(p):
    """The plan in plain lines (the window's "What Finish will do")."""
    lines = []
    k = p["parts"]["keyboard"]
    if k.get("skipped"):
        lines.append("Keyboard: left as it is.")
    else:
        lines.append("Keyboard:")
        lines += ["  - %s" % s["what"] for s in k["steps"]]
        lines += ["  ! %s" % r for r in k["red"]] + ["  %s" % n for n in k["notes"]]
    lk = p["parts"]["look"]
    if lk.get("skipped") or lk.get("nothing"):
        lines.append("Look: left as it is.")
    elif lk.get("error") and not lk.get("folder_icons") and not lk.get("corner_radius"):
        lines.append("Look: %s" % lk["error"])
    else:
        if lk.get("changes"):
            lines.append("Look (through NFUA Studio; Studio's Roll back undoes it):")
            for part, ch in sorted(lk["changes"].items()):
                if isinstance(ch, dict):
                    lines.append("  - %s: %s" % (part, ", ".join(sorted(ch)) or "changed"))
                else:
                    lines.append("  - %s" % part)
        else:
            lines.append("Look:")
        if lk.get("error"):
            lines.append("  ! %s" % lk["error"])
        fi = lk.get("folder_icons")
        if fi:
            label_fi = next((f["title"] for f in studio.FOLDER_STYLES if f["id"] == fi["value"]), fi["value"])
            if fi.get("available"):
                lines.append("  - folder style: %s (nfua-explorer --set folder_icons=%s)" % (label_fi, fi["value"]))
            else:
                lines.append("  - folder style: %s (skipped: NFUA Explorer is not installed)" % label_fi)
        cr = lk.get("corner_radius")
        if cr:
            label_cr = next((c["title"] for c in studio.CORNER_RADII if c["value"] == cr["value"]),
                            "%d px" % cr["value"])
            if cr.get("available"):
                lines.append("  - window corners: %s (%d px; nfua-frames --set corner_radius=%d)"
                             % (label_cr, cr["value"], cr["value"]))
            else:
                lines.append("  - window corners: %s (%d px; skipped: NFUA Frames is not installed)"
                             % (label_cr, cr["value"]))
    ex = p["parts"]["extras"]
    if ex.get("skipped"):
        lines.append("Components: none picked.")
    elif ex.get("error"):
        lines.append("Components: %s" % ex["error"])
    else:
        lines.append("Components (App Installer opens; it asks before it installs anything):")
        if ex.get("apt"):
            lines.append("  - packages: %s" % ", ".join(ex["apt"]))
        lines += ["  - then: %s" % s.get("name", "") for s in ex.get("steps", [])]
        lines += ["  - already there: %s" % a for a in ex.get("already", [])]
        lines += ["  - not available: %s" % u for u in ex.get("unavailable", [])]
        for hk in ex.get("speech_hotkeys", []):
            if hk["do"] == "bind":
                lines.append("  - bind shortcut %s -> %s" % (hk["keys"], hk["command"]))
            elif hk["do"] == "keep":
                lines.append("  - keep shortcut %s (%s)" % (hk["keys"], hk["command"]))
            elif hk["do"] == "taken":
                lines.append("  - shortcut %s already used by %s (left alone)" % (hk["keys"], hk.get("now") or "another shortcut"))
    return lines


def run(choice, on_step=None):
    """Do it (gated). Returns {"ok", "parts": {part: result}, "marker": ...}."""
    safety.require()
    c = normal(choice)
    res = {"ok": True, "parts": {}}
    if c["keyboard"]:
        if on_step:
            on_step("keyboard", "Setting up the keyboard...")
        r = keyboard.apply(c["keyboard"], on_step=(lambda w: on_step("keyboard", w)) if on_step else None)
        res["parts"]["keyboard"] = r
        res["ok"] &= r["ok"]
    if c["look"]:
        if on_step:
            on_step("look", "Applying the look through NFUA Studio...")
        r = studio.apply(c["look"])
        res["parts"]["look"] = r
        res["ok"] &= r["ok"]
    if c["extras"]:
        if on_step:
            on_step("extras", "Opening App Installer...")
        hk = extras.bind_speech_hotkeys(c["extras"], catalog=extras.now())
        r = extras.launch(c["extras"])
        r["ids"] = c["extras"]
        if any(hk[k] for k in ("bound", "kept", "taken", "skipped", "failed")):
            r["speech_hotkeys"] = hk
            if not hk["ok"]:
                r["ok"] = False
                if not r.get("error"):
                    r["error"] = "; ".join("%s: %s" % (f["keys"], f["error"]) for f in hk["failed"])
        res["parts"]["extras"] = r
        res["ok"] &= r["ok"]
    summary = {p: ("skipped" if not c[p] else ("done" if res["parts"][p].get("ok") else "failed")) for p in PARTS}
    res["marker"] = marker.write("finished", {"parts": summary})
    return res


def skip_all():
    safety.require()
    return marker.write("skipped")
