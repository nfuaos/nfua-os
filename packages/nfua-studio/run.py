#!/usr/bin/env python3
"""NFUA Studio: the personalization app of NFUA OS: every icon in one grid with its guidelines
(change, reset, icon packs), presets of the whole look (apply, roll back, export / import with their
icons), and the live desktop editor.

    nfua-studio [--slot ID] [--page icons|presets|desktop]
                                     open it (or bring the open window up at that icon / page;
                                     Settings > Personalization opens it this way)
    nfua-studio --list --json [--filter all|unassigned|fallback|user|thirdparty] [--app APP]
                                     every icon place, what it draws now, the user's choice, and the
                                     presets (read only)
    nfua-studio --check FILE --slot ID [--tint yes|no]
                                     how well a picture fits an icon place (JSON, read only)
    nfua-studio --guide FILE         write the "Icon pack guide" page (HTML)
    nfua-studio --export-pack DEST [--name NAME] [--author TEXT]
                                     the icons you chose as a pack (a folder, or DEST.zip)
    nfua-studio --import-pack PATH --plan    what a pack would set (JSON, nothing saved)
    nfua-studio --import-pack PATH   import it (one backup; --undo puts the old icons back)
    nfua-studio --assign ID FILE [--tint yes|no]   use a picture for an icon place
    nfua-studio --reset ID | --reset-area AREA|APP | --reset-all | --undo
                                     (the last five change your icons: refused from an automation session)
    nfua-studio --presets --json        the presets (built-in and yours) and the parts this system has
    nfua-studio --snapshot --json       the look now, as a preset (read only)
    nfua-studio --apply-preset NAME|FILE --plan   what it would change (JSON, nothing written)
    nfua-studio --apply-preset NAME|FILE | --roll-back | --save-preset NAME | --import-preset FILE
                                     (these change your look or your list: refused from an automation session)
    nfua-studio --export-preset NAME|FILE DEST.nfua-theme
    nfua-studio --icon-looks --json              the icon families, their variants, the one in force
    nfua-studio --apply-look FAMILY=VARIANT ... [--plan]
                                                 switch icon families (one backup; --roll-back undoes it)
    Short forms:
    nfua-studio --apply NAME|FILE [--plan]       = --apply-preset
    nfua-studio --export DEST [--preset NAME]    a bundle (.nfua-theme with its icons and wallpaper)
                                                 of the look now, or of preset NAME
    nfua-studio --import FILE [--plan]           = --import-preset; --plan: what it holds, what it
                                                 would change, whether the name is taken (nothing kept)
    nfua-studio --status | --get KEY | --set KEY=VALUE
    nfua-studio --quit | --version
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_studio import wire   # noqa: E402,F401  (finds the library)
from nfua_studio import APP, VERSION   # noqa: E402
from nfua_common import cli, config, instance, theme   # noqa: E402

SOCK = instance.socket_path(APP)
KEYS = {
    "theme": cli.Word("follow", ("follow", "light", "dark"), "look: follow the apps setting, or pinned light / dark (View > Theme)"),
    "filter": cli.Word("all", ("all", "unassigned", "fallback", "user", "thirdparty"), "which icons the grid shows"),
}
CHANGING = ("--assign", "--reset", "--reset-area", "--reset-all", "--undo")


def cfg_path():
    return config.path(APP, "settings.json")


def stopped_state():
    st = {"visible": False}
    setting = config.read(cfg_path()).get("theme", "follow")
    st.update(theme.status_fields("apps", has_light=True, setting=setting))
    return st


def fail(text, rc=2):
    print("%s: %s" % (APP, text), file=sys.stderr)
    return rc


def opt(args, name, default=None):
    if name in args:
        i = args.index(name)
        if i + 1 >= len(args) or args[i + 1].startswith("--"):
            raise SystemExit(fail("%s needs a value" % name))
        return args[i + 1]
    return default


def tint_opt(args):
    v = opt(args, "--tint")
    if v is None:
        return None
    if v not in ("yes", "no"):
        raise SystemExit(fail("--tint yes|no"))
    return v == "yes"


def out(data):
    print(json.dumps(data, indent=1, ensure_ascii=False))


def qt_offscreen():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from nfua_common.qt import widgets
    return widgets.offscreen_gui_app(APP)


def cmd_check(args, cat):
    from nfua_studio import picture
    sid = opt(args, "--slot")
    path = args[args.index("--check") + 1] if args.index("--check") + 1 < len(args) else None
    if not sid or not path:
        return fail("--check FILE --slot ID")
    slot = cat.get(sid)
    if slot is None:
        return fail("no icon place %r" % sid, 1)
    tint = tint_opt(args)
    _qa = qt_offscreen()
    ic = picture.locate(path)
    msgs = picture.check(ic, slot.sizes, slot.tint if tint is None else tint)
    out({"slot": sid, "icon": {"folder": ic.folder, "name": ic.name, "layout": ic.layout,
                               "files": [p for _k, _z, p in ic.files()]},
         "result": picture.worst(msgs), "messages": [{"level": a, "text": b} for a, b in msgs]})
    return 0 if picture.worst(msgs) != "error" else 1


def cmd_change(args, cat):
    from nfua_studio import apply as applymod
    from nfua_studio import gate, packs, picture, store, userlayer
    before = userlayer.user_choices()

    def done(d):
        """Print D with the launcher icon refresh of the apps whose icon changed (library 0.2.12)."""
        d = dict(d)
        d["launchers"] = applymod.after_change(before, userlayer.user_choices())
        out(d)
    try:
        gate.check()
        if "--undo" in args:
            what = store.undo()
            done({"undone": what or None})
            return 0
        if "--reset-all" in args:
            store.reset_all()
            done({"reset": "all"})
            return 0
        if "--reset-area" in args:
            from nfua_studio import catalog
            what = opt(args, "--reset-area")
            if what in catalog.AREA_TITLE:
                ids, title = cat.chosen_in(area=what), catalog.AREA_TITLE[what]
            elif any(s.app == what for s in cat.slots):
                ids, title = cat.chosen_in(app=what), what
            else:
                return fail("no area or app %r (areas: %s)" % (what, ", ".join(catalog.AREA_TITLE)), 1)
            if ids:
                store.save({sid: None for sid in ids}, "Reset %d icon%s in %s" % (len(ids), "" if len(ids) == 1 else "s", title))
            done({"reset": sorted(ids), "area": what})
            return 0
        if "--reset" in args:
            sid = opt(args, "--reset")
            if cat.get(sid) is None and sid not in store.userlayer.user_choices():
                return fail("no icon place %r" % sid, 1)
            store.save({sid: None}, "Reset %s" % sid)
            done({"reset": sid})
            return 0
        if "--import-pack" in args:
            plan = packs.plan_import(opt(args, "--import-pack"), cat)
            res = packs.apply_import(plan)
            done(res)
            return 0
        # --assign ID FILE
        i = args.index("--assign")
        if len(args) < i + 3:
            return fail("--assign ID FILE")
        sid, path = args[i + 1], args[i + 2]
        slot = cat.get(sid)
        if slot is None:
            return fail("no icon place %r" % sid, 1)
        tint = tint_opt(args)
        _qa = qt_offscreen()
        ic = picture.locate(path)
        msgs = picture.check(ic, slot.sizes, slot.tint if tint is None else tint)
        if picture.worst(msgs) == "error":
            out({"saved": False, "messages": [{"level": a, "text": b} for a, b in msgs]})
            return 1
        source, copied = picture.adopt(ic, sid)
        entry = {"source": source}
        if tint is not None and tint != slot.tint:
            entry["tint"] = tint
        store.save({sid: entry}, "Change %s" % sid)
        done({"saved": True, "slot": sid, "source": source, "copied": len(copied),
             "messages": [{"level": a, "text": b} for a, b in msgs]})
        return 0
    except gate.Refused as e:
        out({"saved": False, "why": str(e)})
        return cli.REFUSED
    except (packs.PackError, ValueError, OSError) as e:
        out({"saved": False, "why": str(e)})
        return 1


PRESET_FLAGS = ("--presets", "--snapshot", "--apply-preset", "--roll-back", "--save-preset", "--import-preset",
                "--export-preset", "--apply", "--export", "--import", "--icon-looks", "--apply-look")
SHORT_FORMS = {"--apply": "--apply-preset", "--import": "--import-preset"}


def cmd_presets(args):
    from nfua_studio import catalog, gate, packs, presets
    args = [SHORT_FORMS.get(a, a) for a in args]
    try:
        if "--icon-looks" in args:
            from nfua_studio import iconlook
            out(iconlook.listing(current=presets.IconLookPart().read()))
            return 0
        if "--apply-look" in args:
            i = args.index("--apply-look")
            pairs = [a for a in args[i + 1:] if not a.startswith("--")]
            if not pairs or any("=" not in a for a in pairs):
                return fail("--apply-look FAMILY=VARIANT [FAMILY=VARIANT ...] [--plan]")
            look = dict(a.split("=", 1) for a in pairs)
            pre = {"format": presets.FORMAT, "kind": presets.KIND, "name": "Icon look", "parts": {"iconlook": look}}
            if "--plan" in args:
                out(presets.plan(pre))
                return 0
            gate.check()
            res = presets.apply(pre)
            out(res.as_dict())
            return 0 if res.ok else 1
        if "--export" in args:
            dest = opt(args, "--export")
            if not dest or dest.startswith("--"):
                return fail("--export DEST [--preset NAME]")
            _qa = qt_offscreen()            # noqa: F841
            name = opt(args, "--preset")
            if name:
                pre, _notes = presets.find(name, catalog.Catalog())
            else:
                pre = presets.snapshot(name=opt(args, "--name", "My look"))
                pre.pop("unreadable", None)
            out({"saved": presets.save_file(pre, dest), "name": pre.get("name", ""),
                 "parts": sorted(pre.get("parts", {}))})
            return 0
        if "--import-preset" in args and "--plan" in args:
            _qa = qt_offscreen()            # noqa: F841 (bundled icons are checked)
            path = opt(args, "--import-preset")
            pre, notes = presets.peek_file(path, catalog.Catalog())
            res = presets.plan(pre)
            res.update(notes=notes, name=pre.get("name", ""), author=pre.get("author", ""),
                       name_taken=any(d.get("name") == pre.get("name") for _p, d in presets.user_presets()),
                       icons=len(pre["parts"].get("icons") or {}))
            out(res)
            return 0
        if "--presets" in args:
            out(presets.listing())
            return 0
        if "--snapshot" in args:
            out(presets.snapshot(name=opt(args, "--name", "Snapshot")))
            return 0
        if "--export-preset" in args:
            i = args.index("--export-preset")
            if len(args) < i + 3:
                return fail("--export-preset NAME|FILE DEST")
            _qa = qt_offscreen()            # noqa: F841
            pre, _notes = presets.find(args[i + 1], catalog.Catalog())
            out({"saved": presets.save_file(pre, args[i + 2])})
            return 0
        if "--apply-preset" in args and "--plan" in args:
            _qa = qt_offscreen()            # noqa: F841
            pre, notes = presets.find(opt(args, "--apply-preset"), peek=True)
            res = presets.plan(pre)
            res["notes"] = notes
            out(res)
            return 0
        gate.check()
        if "--roll-back" in args:
            res = presets.roll_back()
            out(res.as_dict() if res else {"rolled_back": None})
            return 0 if res is None or res.ok else 1
        if "--save-preset" in args:
            name = opt(args, "--save-preset")
            snap = presets.snapshot(name=name)
            snap.pop("unreadable", None)
            out({"saved": presets.store_preset(snap)})
            return 0
        _qa = qt_offscreen()                # noqa: F841 (bundled icons are checked)
        if "--import-preset" in args:
            pre, notes = presets.load_file(opt(args, "--import-preset"), catalog.Catalog())
            out({"saved": presets.store_preset(pre), "notes": notes})
            return 0
        pre, notes = presets.find(opt(args, "--apply-preset"))
        res = presets.apply(pre)
        d = res.as_dict()
        d["notes"] = notes
        out(d)
        return 0 if res.ok else 1
    except gate.Refused as e:
        out({"done": False, "why": str(e)})
        return cli.REFUSED
    except (packs.PackError, presets.PartError, ValueError, OSError) as e:
        out({"done": False, "why": str(e)})
        return 1


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] == ["--version"]:
        print("%s %s" % (APP, VERSION))
        return 0
    if args[:1] and args[0] in cli.HOOKS:
        return cli.run_hooks(args, APP, KEYS, SOCK, cfg_path(), stopped=stopped_state, strict=True,
                             running=lambda: instance.lock_pid(APP))
    if args[:1] == ["--quit"]:
        instance.ask(SOCK, "QUIT", timeout=3)
        return 0
    if any(a in PRESET_FLAGS for a in args):
        return cmd_presets(args)
    needs_catalog = ("--list", "--check", "--guide", "--export-pack", "--import-pack") + CHANGING
    if any(a in needs_catalog for a in args):
        from nfua_studio import catalog
        cat = catalog.Catalog()
        if "--list" in args:
            if "--json" not in args:
                return fail("--list needs --json (the only output form)")
            flt = opt(args, "--filter", "all")
            if flt not in catalog.FILTERS:
                return fail("--filter one of %s" % ", ".join(catalog.FILTERS))
            d = cat.listing(flt, opt(args, "--app"))
            from nfua_studio import presets
            d["presets"] = presets.listing()["presets"]
            out(d)
            return 0
        if "--check" in args:
            return cmd_check(args, cat)
        if "--guide" in args:
            from nfua_studio import guide
            dest = opt(args, "--guide")
            guide.write_guide(cat, dest)
            out({"guide": os.path.abspath(dest), "slots": len(cat)})
            return 0
        if "--export-pack" in args:
            from nfua_studio import packs
            try:
                res = packs.export_pack(opt(args, "--export-pack"), opt(args, "--name", "My icons"),
                                        opt(args, "--author", ""))
            except (packs.PackError, OSError) as e:
                return fail(str(e), 1)
            out(res)
            return 0
        if "--import-pack" in args and "--plan" in args:
            from nfua_studio import packs
            _qa = qt_offscreen()          # noqa: F841 (the checks read pixels)
            try:
                plan = packs.plan_import(opt(args, "--import-pack"), cat)
            except packs.PackError as e:
                return fail(str(e), 1)
            out(plan.as_dict())
            plan.close()
            return 0
        if "--import-pack" in args:
            _qa = qt_offscreen()          # noqa: F841
        return cmd_change(args, cat)
    slot = opt(args, "--slot")
    page = opt(args, "--page")
    dev = "--dev" in args
    if page is not None and page not in ("icons", "presets", "desktop"):
        return fail("--page icons|presets|desktop")
    for a in args:
        if a.startswith("-") and a not in ("--slot", "--page", "--dev"):
            return fail("unknown argument %s (see --help)" % a)
    reply = instance.ask(SOCK, "SHOW\t" + (slot or ""), timeout=5)
    if reply:
        if page:
            instance.ask(SOCK, "PAGE\t" + page, timeout=5)
        return 0
    if reply == "":
        return fail("the open %s does not answer" % APP, 1)
    sys.argv[0] = APP
    from nfua_studio.ui import app
    return app.main(slot, page, dev=dev)


if __name__ == "__main__":
    sys.exit(main())
