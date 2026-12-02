"""What Finish does: the three steps in order, each one only when it was not skipped.

A choice: {"keyboard": {...} | None, "look": {...} | None, "extras": [ids] | None,
           "apps": [ids] | None, "browser": {...} | None}
(None = skipped). `plan(choice)` is the dry run (`--plan`, the "What Finish will do" view);
`run(choice)` does it (gated) and writes the marker.
"""
from . import extras, keyboard, marker, safety, starter, studio

PARTS = ("keyboard", "look", "extras")


def normal(choice):
    c = dict(choice or {})
    out = {}
    out["keyboard"] = keyboard.normal(c["keyboard"]) if c.get("keyboard") else None
    out["look"] = studio.normal(c["look"]) if c.get("look") else None
    out["extras"] = extras.normal(c.get("extras")) or None
    out["apps"] = starter.normal_apps(c.get("apps")) or None
    out["browser"] = starter.normal_browser(c.get("browser"))
    return out


def plan(choice, kb_state=None):
    c = normal(choice)
    p = {"gate": safety.gate(), "marker": marker.path(), "parts": {}}
    p["parts"]["keyboard"] = keyboard.plan(c["keyboard"], kb_state) if c["keyboard"] else {"skipped": True}
    p["parts"]["look"] = studio.plan(c["look"]) if c["look"] else {"skipped": True}
    if c["extras"] or c["apps"] or c["browser"]:
        if c["extras"]:
            ex = extras.plan(c["extras"])
            ex["opens"] = extras.launch_argv(c["extras"])
            ex["ids"] = c["extras"]
            hk = extras.plan_speech_hotkeys(c["extras"], catalog=extras.now())
            if hk:
                ex["speech_hotkeys"] = hk
        else:
            ex = {"ids": [], "opens": None}
        if c["apps"] or c["browser"]:
            sp = starter.plan_apps(c["apps"], c["browser"])
            ex["apps"] = sp["queued"]
            ex["apps_already"] = sp["already"]
            if sp.get("browser"):
                ex["browser"] = sp["browser"]
            if not c["extras"] and sp["queued"]:
                ex["opens"] = sp["queued"][0]["argv"]
            if not sp["available"] and not c["extras"] and not ex.get("error"):
                ex["error"] = "App Installer is not installed."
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
    elif (lk.get("error") and not lk.get("startmenu_layout") and not lk.get("folder_icons")
          and not lk.get("icon_style") and not lk.get("corner_radius")):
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
        sm = lk.get("startmenu_layout")
        if sm:
            label_sm = "Classic 2-column" if sm["value"] == "classic" else "Modern Grid"
            if sm.get("available"):
                lines.append("  - Start menu layout: %s (nfua-startmenu --set layout=%s)" % (label_sm, sm["value"]))
            else:
                lines.append("  - Start menu layout: %s (skipped: NFUA Start menu is not installed)" % label_sm)
        fi = lk.get("folder_icons")
        if fi:
            label_fi = next((f["title"] for f in studio.FOLDER_STYLES if f["id"] == fi["value"]), fi["value"])
            if fi.get("available"):
                lines.append("  - folder style: %s (nfua-explorer --set folder_icons=%s)" % (label_fi, fi["value"]))
            else:
                lines.append("  - folder style: %s (skipped: NFUA Explorer is not installed)" % label_fi)
        ic = lk.get("icon_style")
        if ic:
            label_ic = "Rounded (line)" if ic["value"] == "line" else "Sharp"
            if ic.get("available"):
                lines.append("  - Settings icons: %s (nfua-settings --set icon_style=%s)" % (label_ic, ic["value"]))
            else:
                lines.append("  - Settings icons: %s (skipped: NFUA Settings is not installed)" % label_ic)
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
        has_ids = bool(ex.get("ids"))
        has_apps = bool(ex.get("apps") or ex.get("apps_already") or ex.get("browser"))
        if has_ids:
            lines.append("Components (App Installer opens; it asks before it installs anything):")
        elif has_apps:
            lines.append("Apps & Browser (App Installer confirms before installing anything):")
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
        for a in ex.get("apps", []):
            lines.append("  - open in App Installer: %s (%s)" % (a["title"], a["source"]))
        for a in ex.get("apps_already", []):
            lines.append("  - already installed: %s" % a["title"])
        br = ex.get("browser") or {}
        for act in br.get("actions", []):
            if act["kind"] == "default":
                lines.append("  - set %s as default web browser (%s)" % (br["title"], act["desktop"]))
            elif act["kind"] == "pin":
                lines.append("  - pin %s to the taskbar" % br["title"])
        for note in br.get("notes", []):
            lines.append("  - %s" % note)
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
    has_step3 = bool(c["extras"] or c["apps"] or c["browser"])
    if has_step3:
        if on_step:
            on_step("extras", "Opening App Installer...")
        r = {"ok": True, "ids": list(c["extras"] or ()), "apps": [], "handed": False}
        if c["extras"]:
            hk = extras.bind_speech_hotkeys(c["extras"], catalog=extras.now())
            r_ex = extras.launch(c["extras"])
            r.update(r_ex)
            r["ids"] = list(c["extras"])
            if any(hk[k] for k in ("bound", "kept", "taken", "skipped", "failed")):
                r["speech_hotkeys"] = hk
                if not hk["ok"]:
                    r["ok"] = False
                    if not r.get("error"):
                        r["error"] = "; ".join("%s: %s" % (f["keys"], f["error"]) for f in hk["failed"])
        if c["apps"] or c["browser"]:
            st_cat = starter.now()
            sp = starter.plan_apps(c["apps"], c["browser"], state=st_cat)
            r["apps"] = sp["queued"]
            r["apps_already"] = sp["already"]
            if sp["queued"] and not c["extras"]:
                launch_res = starter.launch_entry(sp["queued"][0]["id"])
                r["launched_entry"] = sp["queued"][0]["id"]
                r["argv"] = launch_res.get("argv")
                r["handed"] = bool(launch_res.get("ok"))
                if not launch_res.get("ok"):
                    r["ok"] = False
                    r["error"] = launch_res.get("error") or "App Installer did not open."
            if c["browser"]:
                br_res = starter.apply_browser_actions(c["browser"], state=st_cat)
                r["browser"] = br_res
                if not br_res.get("ok"):
                    r["ok"] = False
                    err_msg = "; ".join("%s: %s" % (f["kind"], f["error"]) for f in br_res.get("failed", []))
                    r["error"] = (r.get("error") + "; " if r.get("error") else "") + err_msg
        res["parts"]["extras"] = r
        res["ok"] &= r["ok"]
    active = {"keyboard": bool(c["keyboard"]), "look": bool(c["look"]), "extras": has_step3}
    summary = {p: ("skipped" if not active[p] else ("done" if res["parts"][p].get("ok") else "failed")) for p in PARTS}
    res["marker"] = marker.write("finished", {"parts": summary})
    return res


def skip_all():
    safety.require()
    return marker.write("skipped")
