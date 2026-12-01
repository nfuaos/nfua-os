"""The data layer offscreen: user choices file, catalog, picture checks, keeping a picture, backups
and undo, packs (export, import, unsafe packs), how apps pick a change up, the guide."""
import json
import os
import shutil
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fixtures   # noqa: E402
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from nfua_common.qt import widgets   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402
qa = widgets.offscreen_gui_app("nfua-studio-test")

W = fixtures.World()
P = W.make_pictures()
from nfua_studio import apply, catalog, gate, guide, packs, picture, store, userlayer   # noqa: E402

t = Checks("core")
UF = userlayer.user_file()

# ------------------------------------------------------------------ the user file
print("--", "user choices file")
t.eq(UF, os.environ["NFUA_ICONS_FILE"], "the file is $NFUA_ICONS_FILE in tests")
t.eq(userlayer.user_choices(), {}, "no file: nothing chosen")
t.eq(userlayer.user_problems(), [], "no file: no problem")
os.makedirs(os.path.dirname(UF), exist_ok=True)
with open(UF, "w") as f:
    f.write("{ broken")
t.eq(userlayer.user_choices(), {}, "a broken file reads as nothing chosen")
t.ok(userlayer.user_problems() and "JSON" in userlayer.user_problems()[0], "a broken file is reported")
t.raises(ValueError, lambda: userlayer.write_user_choices({"alpha.app": {"source": "x"}}), "a broken file is never overwritten")
with open(UF) as f:
    t.eq(f.read(), "{ broken", "the broken file is left as it was")
with open(UF, "w") as f:
    json.dump({"format": 1, "note": "keep me", "slots": {"alpha.app": {"source": "a/b", "extra": 5}, "bad": 3}}, f)
t.eq(userlayer.user_choices(), {"alpha.app": {"source": "a/b"}}, "entries without a source are left out on read")
userlayer.write_user_choices({"calc.app": {"source": "c/d", "tint": False}})
with open(UF) as f:
    d = json.load(f)
t.eq(d.get("note"), "keep me", "unknown top-level fields are kept on write")
t.eq(d["slots"]["alpha.app"].get("extra"), 5, "unknown per-slot fields are kept on write")
t.eq(d["slots"]["calc.app"], {"source": "c/d", "tint": False}, "a new entry is written with its tint")
before = open(UF).read()
t.raises(ValueError, lambda: userlayer.write_user_choices({"alpha.app": None, "calc.app": {"tint": True}}),
         "a bad entry refuses the whole write")
t.eq(open(UF).read(), before, "all or nothing: the file did not change")
userlayer.clear_user_choices()
t.eq(userlayer.user_choices(), {}, "clear_user_choices empties the choices")

# ------------------------------------------------------------------ catalog
print("--", "catalog")
cat = catalog.Catalog()
ids = [s.id for s in cat.slots]
t.ok("alpha.app" in ids and "calc.menu" in ids and "zeta.thing" in ids, "the apps' slots are found")
t.ok("alpha.old" not in ids, "an old folder of an app that has its new folder is left out (apps.folder decides)")
t.ok("calc.dev" not in ids, "worktrees (-dev) are left out")
t.ok(any(x.startswith("symbol.") for x in ids), "the library's shared symbol slots are in")
t.ok(any("broken" in p for p in cat.problems), "a manifest that cannot be read is listed as a problem")
t.eq(cat.get("calc.app").area, "apps", "calc goes under Apps")
t.eq(cat.get("zeta.thing").area, "other", "an unknown app goes under Other apps")
t.eq(cat.get("symbol.back").area, "shared", "shared symbols have their own area")
t.eq([k for k, _t, _s in cat.areas()][-1], "shared", "Shared symbols come last")
t.eq(cat.get("alpha.app").state(), "fallback", "a slot with only a fallback uses a stand-in")
t.eq(cat.get("alpha.glyph").state(), "none", "a slot with nothing draws nothing")
t.eq(cat.get("calc.menu").state(), "current", "an own current picture")
t.eq(cat.get("calc.old").state(), "thirdparty", "an old third-party picture is marked to replace")
t.eq([s.id for s in cat.select("alpha glyph")], ["alpha.glyph"], "search by words")
t.eq([s.id for s in cat.select("calculator window")], ["calc.app"], "search the where text")
un = [s.id for s in cat.select(flt="unassigned", app="calc")]
t.eq(sorted(un), ["calc.app", "calc.menu", "calc.old"], "filter: not assigned yet")
t.eq([s.id for s in cat.select(flt="thirdparty")], ["calc.old"], "filter: old third-party pictures")
lst = cat.listing()
t.eq(lst["counts"]["slots"], len(cat), "listing counts every slot")
t.ok(all(set(r) >= {"id", "where", "sizes", "state", "user", "draws"} for r in lst["slots"]), "listing rows are complete")

# ------------------------------------------------------------------ pictures
print("--", "picture checks")
ic = picture.locate(P["set_star"])
t.eq((ic.name, ic.layout, ic.folder), ("star", "set", os.path.join(W.pics, "MySet")), "a set's file belongs to set + name")
kinds = sorted(set(k for k, _z, _p in ic.files()))
t.eq(kinds, ["png", "svg", "svg-tintable"], "every form of a set icon is found")
ic2 = picture.locate(P["plain_dot"])
t.eq((ic2.name, ic2.layout), ("dot", "plain"), "a sized PNG belongs to its plain name")
t.eq(sorted(z for _k, z, _p in ic2.files()), [16, 32], "both sizes of the plain icon")
t.eq([i.name for i in picture.icons_in(os.path.join(W.pics, "MySet"))], ["moon", "star"], "icons of a set folder")
t.eq([i.name for i in picture.icons_in(os.path.join(W.pics, "plain"))], ["dot", "ring"], "icons of a plain folder")


def levels(path, sizes=(16, 32), tint=False):
    return picture.check(picture.locate(path), list(sizes), tint)


def has(msgs, level, word):
    return any(lv == level and word.lower() in tx.lower() for lv, tx in msgs)


m = levels(P["good.svg"], tint=True)
t.eq(picture.worst(m), "ok", "a square one-colour SVG with a margin is fine for a tinted slot")
t.ok(has(m, "ok", "sharp at every size"), "SVG: sharp at every size")
m = levels(P["colour.svg"], tint=True)
t.ok(has(m, "warn", "Recolour"), "a colour SVG on a tinted slot: warned to untick Recolour")
m = levels(P["good.svg"], tint=False)
t.ok(has(m, "warn", "currentColor"), "a currentColor SVG on a non-tinted slot draws black: warned")
t.eq(picture.worst(levels(P["script.svg"])), "error", "an SVG with a script is refused")
t.eq(picture.worst(levels(P["entity.svg"])), "error", "an SVG with entities is refused")
t.eq(picture.worst(levels(P["broken.svg"])), "error", "a broken SVG is refused")
t.eq(picture.worst(levels(P["photo.jpg"])), "error", "a JPEG is refused (only SVG and PNG)")
t.eq(picture.worst(levels(P["empty.png"])), "error", "a fully transparent PNG is refused")
m = levels(P["noview.svg"])
t.ok(has(m, "warn", "no viewBox") and has(m, "warn", "not square"), "SVG without viewBox and not square: warned")
m = levels(P["wide.png"])
t.ok(has(m, "warn", "not square"), "a wide PNG: warned")
m = levels(P["opaque.png"])
t.ok(has(m, "warn", "not transparent"), "an opaque background: warned")
m = levels(P["edge.png"])
t.ok(has(m, "warn", "touches the edge"), "a drawing that touches the edge: warned")
m = levels(P["small.png"], sizes=(16, 32))
t.ok(has(m, "warn", "largest PNG is 24 px") and has(m, "warn", "No PNG made for"), "a small PNG: blurry + sizes missing")
m = levels(P["twocol.png"], sizes=(16, 48), tint=True)
t.ok(has(m, "warn", "Recolour"), "a two-colour PNG on a tinted slot: warned")
m = picture.check(picture.locate(os.path.join(W.pics, "MySet", "png-full", "star_16.png")), [16, 48], True)
t.ok(not any(lv == "error" for lv, _x in m), "a set icon checks without errors")
t.eq(picture.device_sizes([16, 24]), [16, 24, 32, 48], "device sizes: 100 % and 200 %")

# ------------------------------------------------------------------ keeping a picture
print("--", "keeping a picture")
src, copied = picture.adopt(picture.locate(P["set_star"]), "alpha.app")
store_dir = picture.store_dir()
t.ok(src.startswith(store_dir) and len(copied) >= 10, "a pick outside the installed roots is COPIED into the store")
t.ok(os.path.isfile(os.path.join(os.path.dirname(src), "svg", "star.svg")), "the set layout is kept in the copy")
t.ok(os.path.isfile(P["set_star"]), "the original is left where it was")
inst = os.path.join(os.path.expanduser("~"), ".local", "share", "nfua", "assets", "Shipped")
os.makedirs(os.path.join(inst, "svg"), exist_ok=True)
with open(os.path.join(inst, "svg", "gear.svg"), "w") as f:
    f.write(fixtures.SVG_GOOD)
src2, copied2 = picture.adopt(picture.locate(os.path.join(inst, "svg", "gear.svg")), "alpha.app")
t.eq((src2, copied2), ("Shipped/gear", []), "an icon in the installed assets folder is named in place")
tmp_set = os.path.join(W.temp_root, "Choosing", "svg")
os.makedirs(tmp_set, exist_ok=True)
with open(os.path.join(tmp_set, "leaf.svg"), "w") as f:
    f.write(fixtures.SVG_GOOD)
src3, copied3 = picture.adopt(picture.locate(os.path.join(tmp_set, "leaf.svg")), "alpha.app")
t.ok(src3.startswith(store_dir) and copied3, "an icon under $NFUA_ASSETS_DIR (only while choosing) is copied")
src4, copied4 = picture.adopt(picture.locate(os.path.join(os.path.dirname(src), "svg", "star.svg")), "alpha.app")
t.eq((src4, copied4), (src, []), "an icon already in the store is not copied again")

# ------------------------------------------------------------------ saving, the user step, undo
print("--", "saving and undo")
os.unlink(UF)
t.eq(store.backups(), [], "no backups yet")
store.save({"alpha.app": {"source": src}}, "Change alpha.app")
cat.refresh()
r = cat.get("alpha.app").resolve(48)
t.eq((r.step, r.kind), ("user", "file"), "the user's choice is step one of the lookup")
t.eq(os.path.basename(r.path), "star_48.png", "the set's PNG made for the size is used")
t.eq(cat.get("alpha.app").state(), "user", "state: chosen by you")
store.save({"calc.menu": {"source": src, "tint": False}}, "Change calc.menu")
cat.refresh()
t.eq(cat.get("calc.menu").resolve(16).tint, False, "the user's tint overrides the slot's")
store.save({"alpha.glyph": {"source": "/nowhere/missing"}}, "Change alpha.glyph")
cat.refresh()
t.eq(cat.get("alpha.glyph").state(), "none", "a choice whose picture is gone falls through to the default")
t.eq(len(store.backups()), 3, "one backup per save")
t.eq(store.undo(), "Change alpha.glyph", "undo says what it undid")
t.ok("alpha.glyph" not in userlayer.user_choices() and "calc.menu" in userlayer.user_choices(), "undo restored the previous file")
store.undo()
store.undo()
t.ok(not os.path.exists(UF), "undo back to the start: the file is gone again (as before)")
t.eq(store.undo(), "", "nothing more to undo")
os.environ["CLAUDE_TEST_GATE"] = "1"
t.raises(gate.Refused, lambda: store.save({"alpha.app": {"source": src}}), "a Claude session cannot save")
t.raises(gate.Refused, lambda: store.undo(), "a Claude session cannot undo")
t.raises(gate.Refused, lambda: store.reset_all(), "a Claude session cannot reset")
t.ok(not os.path.exists(UF), "the gate left the file alone")
del os.environ["CLAUDE_TEST_GATE"]
os.environ["NFUA_STUDIO_READONLY"] = "1"
t.ok(gate.gate() is not None, "$NFUA_STUDIO_READONLY is read-only too")
del os.environ["NFUA_STUDIO_READONLY"]

# ------------------------------------------------------------------ packs
print("--", "packs")
store.save({"alpha.app": {"source": src}, "calc.menu": {"source": src, "tint": False},
            "zeta.thing": {"source": "/gone/away"}}, "three")
out_dir = os.path.join(W.base, "out")
os.makedirs(out_dir, exist_ok=True)
res = packs.export_pack(os.path.join(out_dir, "pack"), "Test pack", "jdoe")
t.eq((res["slots"], res["missing"]), (2, ["zeta.thing"]), "export: the found icons, the missing one named")
lst_path = os.path.join(out_dir, "pack", packs.LIST_NAME)
with open(lst_path) as f:
    pl = json.load(f)
t.eq((pl["kind"], pl["name"], sorted(pl["slots"])), ("nfua-icon-pack", "Test pack", ["alpha.app", "calc.menu"]), "the pack list")
t.eq(pl["slots"]["calc.menu"].get("tint"), False, "the tint goes with the icon")
resz = packs.export_pack(os.path.join(out_dir, "pack.zip"), "Zipped")
t.ok(zipfile.is_zipfile(resz["path"]) and resz["slots"] == 2, "export as a zip")
t.raises(packs.PackError, lambda: packs.export_pack(os.path.join(out_dir, "pack"), "again"), "export never writes into a full folder")
store.reset_all()
plan = packs.plan_import(os.path.join(out_dir, "pack.zip"), cat)
t.eq(len(plan.usable()), 2, "import plan from the zip: both icons usable")
r2 = packs.apply_import(plan)
t.eq(sorted(r2["set"]), ["alpha.app", "calc.menu"], "import sets both")
t.ok(not os.path.exists(plan.root), "the unpacked temporary folder is removed")
t.ok(userlayer.user_choices()["alpha.app"]["source"].startswith(store_dir), "imported icons live in the store")
cat.refresh()
t.eq(cat.get("alpha.app").state(), "user", "the imported icon is drawn")
t.ok(store.undo().startswith("Import icon pack"), "one undo takes the whole import back")
t.eq(userlayer.user_choices(), {}, "after the undo: as before the import")
# a pack with an unknown slot, an icon outside the pack, a missing icon
bad = os.path.join(out_dir, "badpack")
os.makedirs(os.path.join(bad, "icons"), exist_ok=True)
with open(os.path.join(bad, "icons", "ok.svg"), "w") as f:
    f.write(fixtures.SVG_GOOD)
with open(os.path.join(bad, packs.LIST_NAME), "w") as f:
    json.dump({"format": 1, "kind": packs.KIND, "name": "Bad", "slots": {
        "alpha.app": {"icon": "icons/ok"}, "nobody.here": {"icon": "icons/ok"},
        "calc.app": {"icon": "../../pics/good"}, "calc.menu": {"icon": "icons/none"},
        "alpha.glyph": {"icon": "/etc/passwd"}}}, f)
os.symlink(P["good.svg"], os.path.join(bad, "icons", "link.svg"))
with open(os.path.join(bad, packs.LIST_NAME)) as f:
    d = json.load(f)
d["slots"]["zeta.thing"] = {"icon": "icons/link"}
with open(os.path.join(bad, packs.LIST_NAME), "w") as f:
    json.dump(d, f)
plan = packs.plan_import(bad, cat)
rows = {r["slot"]: r for r in plan.rows}
t.eq([r["slot"] for r in plan.usable()], ["alpha.app"], "only the good icon of a bad pack is usable")
t.ok(not rows["nobody.here"]["known"], "an unknown slot is skipped")
t.ok("outside" in rows["calc.app"]["messages"][0] and "outside" in rows["alpha.glyph"]["messages"][0], "paths out of the pack are refused")
t.ok("outside" in rows["zeta.thing"]["messages"][0], "a link that points out of the pack is refused")
t.ok("no picture" in rows["calc.menu"]["messages"][0], "a missing icon is reported")
plan.close()
slip = os.path.join(out_dir, "slip.zip")
with zipfile.ZipFile(slip, "w") as z:
    z.writestr(packs.LIST_NAME, json.dumps({"format": 1, "kind": packs.KIND, "slots": {}}))
    z.writestr("../evil.txt", "x")
t.raises(packs.PackError, lambda: packs.plan_import(slip, cat), "a zip with ../ names is refused")
t.ok(not os.path.exists(os.path.join(picture.store_dir(), "..", "evil.txt")), "nothing was written outside")
t.raises(packs.PackError, lambda: packs.plan_import(P["good.svg"], cat), "a file that is no pack is refused")
os.environ["CLAUDE_TEST_GATE"] = "1"
plan = packs.plan_import(os.path.join(out_dir, "pack"), cat)
t.raises(gate.Refused, lambda: packs.apply_import(plan), "a Claude session cannot import")
t.eq(userlayer.user_choices(), {}, "the refused import saved nothing")
del os.environ["CLAUDE_TEST_GATE"]

# ------------------------------------------------------------------ applying
print("--", "applying a change")
tbl = apply.shell_apps()
t.eq(tbl.get("nfua-alpha"), {"id": "alpha", "kind": "resident"}, "apps.toml read from the shell folder")
src_alpha = cat.get("alpha.app").src
t.eq(apply.how(src_alpha, tbl), ("restart", "alpha"), "a resident app: restart to apply")
t.eq(apply.how(cat.get("calc.app").src, tbl), ("next-start", "calc"), "an on-demand app: next start")
t.eq(apply.how(cat.get("symbol.back").src, tbl), (None, None), "shared symbols: no single app")
W.write("nfua-alpha/tests/x.py", "assets.on_change(cb)\n")
apply._WATCH.clear()
t.eq(apply.how(src_alpha, tbl), ("restart", "alpha"), "a mention in its tests does not count")
W.write("nfua-alpha/ui.py", "from nfua_common import assets\nassets.on_change(self.redraw)\n")
apply._WATCH.clear()
t.eq(apply.how(src_alpha, tbl), ("live", "alpha"), "an app that subscribes to assets.on_change: live, no restart")
os.unlink(os.path.join(W.apps, "nfua-alpha", "ui.py"))
apply._WATCH.clear()
t.ok(apply.is_launcher_slot("calc.app") and not apply.is_launcher_slot("calc.menu"), "an app's own icon is its launcher's")
from nfua_common import assets as _assets   # noqa: E402
t.eq(apply.library_renders_launchers(), hasattr(_assets, "refresh_launcher_icons"), "launchers follow once the library renders them")
argv = apply.restart_app("alpha")
t.eq(argv[1:], ["--restart", "alpha"], "restart goes through the shell tool's own --restart")
import time   # noqa: E402
end = time.time() + 5
while time.time() < end and not os.path.exists(W.shell_log):
    time.sleep(0.05)
t.eq(open(W.shell_log).read().strip() if os.path.exists(W.shell_log) else "", "--restart alpha", "the stand-in shell tool got the call")
os.environ["CLAUDE_TEST_GATE"] = "1"
t.raises(gate.Refused, lambda: apply.restart_app("alpha"), "a Claude session cannot restart apps")
del os.environ["CLAUDE_TEST_GATE"]

# ------------------------------------------------------------------ guide
print("--", "guide")
html = guide.guide_html(cat, made="2026-01-01")
t.ok(all(s.id in html for s in cat.slots), "the guide lists every slot")
t.ok("200 %" in html and "currentColor" in html, "the guide explains sizes and recolouring")
g = dict(guide.guidelines(cat.get("alpha.glyph")))
t.ok("16, 20" in g["Drawn at"] and "32, 40" in g["Drawn at"], "guidelines: the sizes at 100 % and 200 %")
t.ok("ONE colour" in g["Colour"] and "Small sizes" in g, "guidelines: one colour, small sizes")
t.ok("Full colour" in dict(guide.guidelines(cat.get("alpha.app")))["Colour"], "an app icon: full colour")

# AUD-56 + worktree deduplication: a side git worktree (.git is a file) with the same app id must be ignored
wt = os.path.join(W.apps, "nfua-alpha-h12")
os.makedirs(os.path.join(wt, "assets"), exist_ok=True)
with open(os.path.join(wt, ".git"), "w") as _f:
    _f.write("gitdir: ../.git/worktrees/nfua-alpha-h12\n")
with open(os.path.join(wt, "assets", "slots.json"), "w") as _f:
    json.dump({"app": "alpha", "title": "Alpha", "area": "apps",
               "slots": {"alpha.app": {"where": "dup", "kind": "app", "sizes": [32]}}}, _f)
cat_wt = catalog.Catalog()
t.ok(not any("alpha.app" in p for p in cat_wt.problems), "side git worktree does not emit duplicate slot warnings", cat_wt.problems)
shutil.rmtree(wt)

from nfua_studio import iconlook as _il   # noqa: E402
_fam_path = os.path.join(os.path.dirname(os.path.dirname(_il.__file__)), "nfua_studio", "data", "icon-families.json")
with open(_fam_path) as _f:
    _fam = json.load(_f)
t.eq(_fam.get("roots"), ["/usr/share/nfua/icons"], "AUD-56: shipped icon roots use /usr/share/nfua/icons", _fam.get("roots"))
_all_keys = {k for fam in (_fam.get("families") or {}).values() for k in (fam.get("map") or {})}
t.ok("admin-autorunstuner" not in _all_keys and "app-twincmd" not in _all_keys,
     "AUD-56: removed excluded third-party/dev map rows", sorted(_all_keys))

t.eq(W.real_unchanged(), [], "the real user's icon files were not touched")
from nfua_common import testing   # noqa: E402
testing.qt_exit(t)
