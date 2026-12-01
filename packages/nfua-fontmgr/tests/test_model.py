"""The font model and the command line, in the fixture world (private fontconfig, throwaway
HOME, stand-in dpkg). Run inside nfua_hidden. Real font files are only read."""

import json
import os
import pwd
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
REAL = pwd.getpwuid(os.getuid()).pw_dir
if os.path.realpath(os.environ.get("HOME", REAL)) == os.path.realpath(REAL):
    sys.exit("FAIL the test needs a throwaway HOME")

import fixture   # noqa: E402

W = os.environ["W"]
FX = fixture.build(W)

import fontdb   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

t = Checks("model")
REAL_CACHE = os.path.join(REAL, ".cache", "fontconfig")
REAL_STAMP = None
try:
    REAL_STAMP = os.stat(REAL_CACHE).st_mtime_ns
except OSError:
    pass


def fams():
    return fontdb.families()


def listing():
    t.eq(fontdb.user_font_dir(), os.path.join(os.environ["HOME"], ".local", "share", "fonts"), "user folder inside the throwaway HOME")
    f = fams()
    t.eq(sorted(f), ["DejaVu Sans", "DejaVu Serif", "Lato", "Liberation Mono", "Noto Sans Thai"], "families of the fixture")
    a = f["Lato"]
    t.eq([x.style for x in a.faces], ["Regular", "Italic", "Bold", "Bold Italic"], "Lato: 4 styles in the folder's order, the link latoi.ttf shown once")
    t.ok(not any(x.file.endswith("latoi.ttf") for x in a.faces), "the real file is kept, not the link")
    t.eq(a.regular().style, "Regular", "the tile face is Regular")
    t.ok(a.system and not a.user, "Lato is a system font")
    t.eq(f["DejaVu Sans"].regular().style, "Book", "DejaVu's Book counts as regular")
    info = fontdb.font_info(a.regular().file)
    t.ok((info.get("version") or "").startswith("Version 2.0"), "name table: version", info.get("version"))
    t.eq(info.get("embedding"), "Installable", "OS/2: embedding rights")
    t.ok("Dziedzic" in fontdb.designer(a.regular(), info), "designer from the name table", fontdb.designer(a.regular(), info))
    t.eq(fontdb.kind_text(info, a.regular().file), "OpenType Layout, TrueType Outlines", "the kind line")
    thai = f["Noto Sans Thai"].regular().file
    t.eq(fontdb.kind_text(fontdb.font_info(thai), thai), "OpenType Layout, Digitally Signed, TrueType Outlines",
         "the kind line of a signed font")
    t.eq(fontdb.category(a.regular()), "Text", "category Text")
    t.eq(fontdb.font_info(os.path.join(FX["downloads"], "broken.ttf")), {}, "not a font: no info, no crash")
    ttc = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    if os.path.exists(ttc):                                        # read-only
        i1 = fontdb.font_info(ttc, 1)
        t.ok(i1.get("family", "").startswith("Noto Sans CJK"), "collection: face 1 read by index", i1.get("family"))


def packages():
    a = fams()["Lato"]
    o = fontdb.owners(a.files)
    t.eq(set(o.values()), {"fonts-lato"}, "owner of every Lato file (stand-in dpkg)")
    r = fontdb.delete_reason(a.faces[0], o[a.faces[0].file])
    t.ok("fonts-lato" in r and "Installed Programs" in r, "the refusal names the package", r)
    t.eq(fontdb.owners([os.path.join(FX["downloads"], "readme.txt")]), {os.path.join(FX["downloads"], "readme.txt"): None}, "no owner: None")
    t.raises(fontdb.Refused, lambda: fontdb.delete([a.faces[0].file]), "deleting a system font is refused")
    t.ok(os.path.exists(a.faces[0].file), "the system file is still there")


def guard():
    t.raises(fontdb.Refused, lambda: fontdb.guard(os.path.join(REAL, ".local/share/fonts/x/y.ttf")),
             "guard: the real font folder is refused in a test")
    t.raises(fontdb.Refused, lambda: fontdb.guard(os.path.join(REAL, ".config/fontconfig/conf.d/x.conf")),
             "guard: the real fontconfig folder is refused")
    t.raises(fontdb.Refused, lambda: fontdb.guard("/usr/share/fonts/x.ttf"), "guard: a system folder is refused")
    old = os.environ["HOME"]
    try:
        os.environ["HOME"] = REAL
        t.raises(fontdb.Refused, lambda: fontdb.guard(os.path.join(REAL, "Claude", "x")),
                 "guard: everything refused when HOME is the real home")
    finally:
        os.environ["HOME"] = old
    fontdb.guard(os.path.join(fontdb.user_font_dir(), "x.ttf"))
    t.ok(True, "guard: the throwaway user folder is allowed")


def install():
    dl = FX["downloads"]
    plans = fontdb.plan_install([dl])
    by = {os.path.relpath(p.src, dl): p for p in plans}
    t.ok("readme.txt" not in by, "only font files are taken from a folder")
    t.ok("pack/sub/LiberationSans-Bold.ttf" in by, "folders are walked")
    t.ok(not by["broken.ttf"].valid, "a broken .ttf is found invalid")
    t.eq(by["DejaVuSans.ttf"].conflict, "system", "DejaVu Sans: same face as a system font")
    t.eq(by["LiberationSerif-Regular.ttf"].conflict, None, "Liberation Serif: new")
    t.eq(by["LiberationSerif-Regular.ttf"].dest,
         os.path.join(fontdb.user_font_dir(), "Liberation Serif", "LiberationSerif-Regular.ttf"), "goes to ~/.local/share/fonts/<family>/")
    fontdb.install(plans)
    t.eq(by["broken.ttf"].result, "invalid", "broken: invalid, with plain words")
    t.ok("does not appear to be a valid font" in (by["broken.ttf"].error or ""), "the invalid text", by["broken.ttf"].error)
    t.eq(by["DejaVuSans.ttf"].result, "skipped", "a duplicate without a decision is skipped")
    t.eq(by["LiberationSerif-Bold.ttf"].result, "installed", "installed")
    f = fams()
    t.ok("Liberation Serif" in f and f["Liberation Serif"].user and len(f["Liberation Serif"].faces) == 3,
         "fontconfig lists Liberation Serif from the user folder (fc-cache done)")
    t.ok("Liberation Sans" in f and len(f["Liberation Sans"].faces) == 2, "folder install: Liberation Sans 2 styles")
    t.ok("Noto Sans Armenian" in f, "Noto Sans Armenian installed")
    t.ok(os.listdir(os.path.join(W, "fc-cache")), "the cache was written in the private cache folder")
    # the same again: a conflict with the user's own copy
    again = fontdb.plan_install([os.path.join(dl, "LiberationSerif-Regular.ttf")])
    t.eq(again[0].conflict, "user", "installing twice: conflict with your own copy")
    again[0].decision = "replace"
    fontdb.install(again)
    t.eq(again[0].result, "replaced", "replaced")
    tr = os.path.join(fontdb.trash_dir(), "info")
    t.ok(any(n.startswith("LiberationSerif-Regular") for n in os.listdir(tr)), "the old copy went to the Recycle Bin")
    t.eq(len(fams()["Liberation Serif"].faces), 3, "still 3 styles after the replace")
    sysdup = fontdb.plan_install([os.path.join(dl, "DejaVuSans.ttf")])
    sysdup[0].decision = "install"
    fontdb.install(sysdup)
    t.eq(sysdup[0].result, "installed", "a system duplicate can be added as your own copy")
    d = fams()["DejaVu Sans"]
    t.ok(d.user and d.system, "DejaVu Sans now has a system and a user copy")
    inside = fontdb.plan_install([sysdup[0].dest])
    t.eq(inside[0].conflict, "self", "a file inside the font folder is already installed")


def hide_show():
    a = fams()["Lato"]
    fontdb.hide(a.files)
    hf = fontdb.hidden_files()
    t.ok(any(p.endswith("latoi.ttf") for p in hf), "hiding also names the link latoi.ttf", hf)
    t.eq(len(hf), 5, "4 files + 1 link hidden")
    with open(fontdb.hidden_file()) as f:
        text = f.read()
    t.ok("<rejectfont>" in text and "<glob>" in text, "the include file has rejectfont globs")
    r = subprocess.run(["fc-list", ":family=Lato", "file"], capture_output=True, text=True)
    t.eq(r.stdout.strip(), "", "fontconfig no longer offers Lato")
    a2 = fams()["Lato"]
    t.ok(a2.hidden and len(a2.faces) == 4, "the folder still lists Lato, hidden, 4 styles")
    m = subprocess.run(["fc-match", "Lato", "family"], capture_output=True, text=True).stdout.strip()
    t.ok(m != "Lato", "fc-match Lato gives another family", m)
    fontdb.show(a2.files)
    t.ok(not os.path.exists(fontdb.hidden_file()), "showing everything removes the include file")
    t.ok(not fams()["Lato"].hidden, "Lato shown again")
    fontdb.hide([fams()["DejaVu Serif"].files[0]])
    fontdb.show_all()
    t.eq(fontdb.hidden_files(), [], "Restore default font settings: nothing hidden")
    real_conf = os.path.join(REAL, ".config", "fontconfig", "conf.d", fontdb.HIDDEN_NAME)
    t.ok(not os.path.exists(real_conf), "nothing written to the real fontconfig folder")


def delete():
    f = fams()["Liberation Serif"]
    files = f.files
    fontdb.hide(files[:1])
    moved = fontdb.delete(files)
    t.eq(len(moved), 3, "3 user files moved to the Recycle Bin")
    t.ok(not os.path.exists(os.path.join(fontdb.user_font_dir(), "Liberation Serif")), "the empty family folder is gone")
    t.ok("Liberation Serif" not in fams(), "fontconfig forgets it")
    t.eq(fontdb.hidden_files(), [], "a deleted hidden file leaves the hidden list")
    info = os.path.join(fontdb.trash_dir(), "info")
    ti = [n for n in os.listdir(info) if n.startswith("LiberationSerif-Bold")]
    with open(os.path.join(info, ti[0])) as fh:
        txt = fh.read()
    t.ok(txt.startswith("[Trash Info]\nPath=") and "DeletionDate=" in txt, "trashinfo written (restorable)")
    mixed = fams()["DejaVu Sans"]
    t.raises(fontdb.Refused, lambda: fontdb.delete(mixed.files), "a mixed family: the system files refuse the whole call")
    fontdb.delete([x.file for x in mixed.faces if x.user])
    t.ok(not fams()["DejaVu Sans"].user, "only the user copy of DejaVu Sans was deleted")


def cli():
    run = [sys.executable, os.path.join(HERE, "run.py")]

    def go(*a):
        return subprocess.run(run + list(a), capture_output=True, text=True, timeout=60)
    r = go("--status")
    t.eq(r.returncode, 0, "--status exits 0")
    st = json.loads(r.stdout)
    t.ok(st.get("running") is False and st.get("families", 0) >= 6 and st.get("font_smoothing") == "off",
         "--status: not running, counts, font smoothing", r.stdout[:300])
    t.eq(st.get("theme"), "dark", "--status: theme")
    r = go("--set", "view=details")
    t.eq(r.returncode, 0, "--set view=details", r.stderr)
    r = go("--get", "view")
    t.ok(r.returncode == 0 and "details" in r.stdout, "--get view", r.stdout)
    t.eq(go("--set", "view=tiles").returncode, 1, "--set a bad value: 1")
    t.eq(go("--get", "nosuchkey").returncode, 1, "--get an unknown key: 1")
    t.eq(go("--bogus").returncode, 2, "an unknown argument: 2")
    t.eq(go("--view").returncode, 2, "--view without a file: 2")
    t.eq(go("--view", "/nonexistent/x.ttf").returncode, 1, "--view a missing file: 1")
    t.eq(go("--install").returncode, 2, "--install without files: 2")
    src = os.path.join(FX["downloads"], "LiberationSerif-Italic.ttf")
    r = go("--install", src)
    t.eq(r.returncode, 0, "--install a new font: 0", r.stdout + r.stderr)
    t.ok('"installed"' in r.stdout, "--install prints the result", r.stdout)
    r = go("--install", src)
    t.eq(r.returncode, 1, "--install a duplicate: 1 (skipped)")
    t.ok("--replace" in r.stdout, "the skip says how to replace", r.stdout)
    r = go("--install", "--replace", src)
    t.ok(r.returncode == 0 and '"replaced"' in r.stdout, "--install --replace", r.stdout)
    r = go("--install", os.path.join(FX["downloads"], "broken.ttf"))
    t.eq(r.returncode, 1, "--install a broken file: 1")
    r = go("--list", "--json")
    lst = json.loads(r.stdout)
    t.ok(any(x["family"] == "Liberation Serif" and x["user"] for x in lst), "--list --json shows your font")
    r = go("--list")
    t.ok("Lato  [Regular; Italic; Bold; Bold Italic; system]" in r.stdout, "--list text", r.stdout[:300])
    r = go("--help")
    t.ok(r.returncode == 0 and "--view FILE" in r.stdout, "--help")


def old_name():
    from nfua_common import apps
    olds = apps.names("nfua-fontmgr", "folder")[1:]
    t.ok(bool(olds), "the rename table knows the old name", olds)
    return olds[0] if olds else None


def old_hidden():
    """A hidden-fonts file written under the old name still hides; the next change moves its
    fonts into the new file and removes the old one (no second rule file)."""
    old = old_name()
    if not old:
        return
    oldf = os.path.join(os.path.dirname(fontdb.hidden_file()), "60-%s-hidden.conf" % old)
    os.makedirs(os.path.dirname(oldf), exist_ok=True)
    a = fams()["Lato"]
    fontdb.write_hidden(a.files)
    os.rename(fontdb.hidden_file(), oldf)
    t.eq(fontdb.old_hidden_files(), [oldf], "the old file is found")
    t.ok(len(fontdb.hidden_files()) >= 4, "its fonts count as hidden", fontdb.hidden_files())
    t.ok(fams()["Lato"].hidden, "the folder shows Lato hidden from the old file")
    fontdb.hide([fams()["DejaVu Serif"].files[0]])
    t.ok(not os.path.exists(oldf), "the next Hide removed the old file")
    hf = fontdb.hidden_files()
    t.ok(len(hf) >= 5 and any("Lato" in p or "lato" in p for p in hf), "the new file has both", hf)
    fontdb.show_all()
    t.eq(fontdb.hidden_files(), [], "Restore: nothing hidden, no file left")
    t.ok(not os.path.exists(oldf) and not os.path.exists(fontdb.hidden_file()), "both files gone")


def migrate():
    """The options of the old folder are copied once to ~/.config/nfua/fontmgr; the old copy stays."""
    old = old_name()
    if not old:
        return
    env = dict(os.environ)
    env.pop("NFUA_FONTMGR_CONFIG", None)
    home = env["HOME"]
    cfg = env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    oldd = os.path.join(cfg, old)
    newd = os.path.join(cfg, "nfua", "fontmgr")
    os.makedirs(oldd, exist_ok=True)
    with open(os.path.join(oldd, "config.json"), "w") as f:
        json.dump({"view": "details"}, f)
    run = [sys.executable, os.path.join(HERE, "run.py")]

    def go(*a):
        return subprocess.run(run + list(a), capture_output=True, text=True, timeout=60, env=env)
    t.ok(not os.path.exists(newd), "no new folder before the first start")
    r = go("--get", "view")
    t.ok(r.returncode == 0 and "details" in r.stdout, "first start: the old option is read", r.stdout + r.stderr)
    t.ok(os.path.isfile(os.path.join(newd, "config.json")), "the new folder has the copy")
    t.ok(os.path.isfile(os.path.join(oldd, "config.json")), "the old copy stays")
    t.eq(go("--set", "view=icons").returncode, 0, "--set writes the new file")
    r = go("--get", "view")
    t.ok("icons" in r.stdout, "second start: the new file wins, no second copy", r.stdout)
    with open(os.path.join(oldd, "config.json")) as f:
        t.eq(json.load(f).get("view"), "details", "the old file is left as it was")


def same_basename_and_glob():
    import shutil
    import struct
    import zlib
    dl = FX["downloads"]
    # 1. Same-basename multi-style collision (batch & sequential)
    sb_dir = os.path.join(W, "samebase")
    os.makedirs(os.path.join(sb_dir, "reg"), exist_ok=True)
    os.makedirs(os.path.join(sb_dir, "bold"), exist_ok=True)
    r_src = os.path.join(sb_dir, "reg", "font.ttf")
    b_src = os.path.join(sb_dir, "bold", "font.ttf")
    shutil.copyfile(os.path.join(dl, "LiberationSerif-Regular.ttf"), r_src)
    shutil.copyfile(os.path.join(dl, "LiberationSerif-Bold.ttf"), b_src)

    batch = fontdb.plan_install([r_src, b_src])
    t.eq(len(batch), 2, "same-basename batch plans 2 files")
    t.ok(batch[0].dest != batch[1].dest, "batch disambiguates dests: %s vs %s" % (batch[0].dest, batch[1].dest))
    t.eq((batch[0].conflict, batch[1].conflict), (None, None), "no false conflict in same-basename batch")
    fontdb.install(batch)
    ls = fams().get("Liberation Serif")
    t.ok(ls is not None and {"Regular", "Bold"}.issubset(set(ls.styles())),
         "batch installs both Regular and Bold without overwriting")
    fontdb.delete(ls.files)

    # Sequential: Regular first, then Bold with same basename
    p1 = fontdb.plan_install([r_src])
    fontdb.install(p1)
    p2 = fontdb.plan_install([b_src])
    t.eq(p2[0].conflict, None, "sequential same-basename different style has no conflict")
    t.ok(p2[0].dest != p1[0].dest, "sequential disambiguates dest: %s" % p2[0].dest)
    fontdb.install(p2)
    ls2 = fams().get("Liberation Serif")
    t.ok(ls2 is not None and {"Regular", "Bold"}.issubset(set(ls2.styles())),
         "sequential install preserves both Regular and Bold")

    # Re-installing Bold targets Bold's disambiguated file, not Regular's
    p3 = fontdb.plan_install([b_src])
    t.eq(p3[0].conflict, "user", "re-installing Bold conflicts with user Bold copy")
    t.eq(p3[0].dest, p2[0].dest, "re-installing Bold targets Bold file, not Regular")
    p3[0].decision = "replace"
    fontdb.install(p3)
    t.ok(os.path.exists(p1[0].dest) and os.path.exists(p2[0].dest),
         "replacing Bold leaves Regular intact on disk")
    fontdb.delete(fams()["Liberation Serif"].files)

    # 2. Variable font [wght] literal file matching in write_hidden / hidden_files + live fontconfig
    if "Noto Sans Armenian" in fams():
        fontdb.delete(fams()["Noto Sans Armenian"].files)
    var_dir = os.path.join(fontdb.user_font_dir(), "VarBracketTest")
    os.makedirs(var_dir, exist_ok=True)
    var_font = os.path.join(var_dir, "TestFont[wght].ttf")
    shutil.copyfile(os.path.join(dl, "NotoSansArmenian-Regular.ttf"), var_font)
    fontdb.rebuild_cache()
    t.ok("Noto Sans Armenian" in fams(), "bracketed filename font indexed by fontconfig")
    fontdb.hide([var_font])
    with open(fontdb.hidden_file()) as f:
        xml_text = f.read()
    t.ok('<patelt name="file"><string>' in xml_text and "TestFont[wght].ttf" in xml_text,
         "write_hidden uses literal pattern match for bracketed [wght] path", xml_text)
    t.ok(var_font in fontdb.hidden_files(), "hidden_files reads back bracketed path")
    r_fc = subprocess.run(["fc-list", ":family=Noto Sans Armenian", "file"], capture_output=True, text=True)
    t.eq(r_fc.stdout.strip(), "", "fontconfig hides bracketed [wght] font")
    t.ok(fams()["Noto Sans Armenian"].hidden, "all_faces still lists hidden [wght] font")
    fontdb.show([var_font])
    t.ok(not fams()["Noto Sans Armenian"].hidden, "show restores hidden [wght] font")
    fontdb.delete([var_font])

    # 3. Bounded WOFF decompression bomb guard
    bomb = zlib.compress(b"A" * 4096)
    woff_p = os.path.join(W, "bomb.woff")
    # WOFF1 header (44 bytes) + 1 table dir entry (20 bytes) + compressed payload
    hdr = struct.pack(">4sIIHHIHHIIIII", b"wOFF", 0x00010000, 64 + len(bomb), 1, 0, 100, 1, 0, 0, 0, 0, 0, 0)
    tbl = struct.pack(">4sIIII", b"name", 64, len(bomb), 16, 0)
    with open(woff_p, "wb") as f:
        f.write(hdr + tbl + bomb)
    t.eq(fontdb.font_info(woff_p), {}, "WOFF zlib bomb rejected safely")


for fn in (listing, packages, guard, install, hide_show, old_hidden, delete, same_basename_and_glob, cli, migrate):
    t.section(fn)
stamp = None
try:
    stamp = os.stat(REAL_CACHE).st_mtime_ns
except OSError:
    pass
t.eq(stamp, REAL_STAMP, "the real ~/.cache/fontconfig folder was not touched")
sys.exit(t.finish())
