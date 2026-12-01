"""The engine and the command line in a fenced fake world (stand-in gio, never a real device):
the volume monitor parse, stable ids, dates (EXIF, HEIC, video, name, modified), bundles (Live
Photo, RAW + JPEG, edit files), skipped folders, groups and folder patterns, importing from a
phone / iPhone / camera / card, "new since last import", duplicates by content, name clashes,
delete-after only after a verified copy, the locked iPhone, the Claude gate and the fence.
The real state and Pictures / Videos stay unchanged."""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_import import wire   # noqa: E402,F401
from nfua_common import testing   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import sandbox   # noqa: E402
from sandbox import CAMERA, IPHONE, IPHONE_DOCS, IPHONE_PTP, PIXEL, T   # noqa: E402

testing.require_harness()
t = Checks("engine")
before = sandbox.fingerprint()
w = sandbox.World()
w.apply()
import tempfile   # noqa: E402
tempfile.tempdir = None
from nfua_import import devices, gioio, importer, listing, media, plan, safety, scan, settings, state   # noqa: E402

RUN = [sys.executable, os.path.join(HERE, "run.py")]


def cli(*args, env=None, timeout=120):
    r = subprocess.run(RUN + [str(a) for a in args], capture_output=True, text=True, timeout=timeout,
                       env=env or w.env())
    try:
        return r.returncode, json.loads(r.stdout)
    except ValueError:
        return r.returncode, {"raw": r.stdout + r.stderr}


def dev(spec):
    return devices.resolve(spec, devices.discover())


def fresh_plan(spec, **kw):
    d = dev(spec)
    p, why = listing.make_plan(d, **kw)
    return d, p, why


try:
    # ---- the volume monitor ----
    devs = devices.discover()
    ids = {d["id"]: d for d in devs}
    t.eq(sorted(ids), sorted(["mtp:Google_Pixel_7_ABC123", "afc:00008110-001A2B3C4D5E801E",
                              "gphoto2:Canon_Inc._Canon_EOS_R6", "uuid:" + sandbox.CARD_UUID]),
         "four devices with stable ids (the USB stick without DCIM is not one)")
    t.eq([ids[k]["kind"] for k in sorted(ids)], ["iphone", "camera", "phone", "card"], "kinds")
    t.eq(ids["mtp:Google_Pixel_7_ABC123"]["name"], "Pixel 7", "names from the volume monitor")
    t.eq(ids["uuid:" + sandbox.CARD_UUID]["path"], w.card, "the card is read as a local folder")
    t.eq(dev(PIXEL + "Internal%20shared%20storage/DCIM")["id"], "mtp:Google_Pixel_7_ABC123",
         "--device with a URI inside the phone")
    t.eq(dev("mtp:Google_Pixel_7_ABC123")["name"], "Pixel 7", "--device by id")
    t.eq(dev("canon eos r6")["kind"], "camera", "--device by name (any case)")
    t.eq(dev(w.card)["id"], "uuid:" + sandbox.CARD_UUID, "--device by the card's folder")
    t.eq(dev(w.stick)["kind"], "folder", "--device with any other folder")
    t.eq(dev("mtp://Nope/"), None, "an unknown URI")
    txt = """Volume(0): Old Camera
  Type: GProxyVolume (GProxyVolumeMonitorGPhoto2)
  activation_root=gphoto2://[usb:001,005]/
Mount(0): Docs -> afc://00008110-001A2B3C4D5E801E:3/
  Type: GProxyMount (GProxyVolumeMonitorAFC)
"""
    ents = gioio.parse_mounts(txt)
    t.eq(devices.from_entry(ents[0])["id"], "gphoto2:Old_Camera", "a camera on a USB port: the id is not the port")
    t.eq(devices.from_entry(ents[1])["uri"], "afc://00008110-001A2B3C4D5E801E/",
         "the iPhone's documents service leads to its media root afc://UDID/")

    # ---- dates and bundles ----
    t.eq(media.exif(sandbox.jpeg(T(2026, 1, 2, 3, 4, 5)))["time"], T(2026, 1, 2, 3, 4, 5), "EXIF date of a JPEG")
    t.eq(media.exif(sandbox.heic(T(2025, 5, 6, 7, 8, 9), b"x"))["time"], T(2025, 5, 6, 7, 8, 9), "EXIF date in a HEIC")
    t.eq(media.name_time("PXL_20261101_101500123.jpg"), T(2026, 11, 1, 10, 15), "date from a Pixel name")
    t.eq(media.name_time("Screenshot_2026-11-06-09-00-00.png"), T(2026, 11, 6, 9), "date from a screenshot name")
    t.eq(media.name_time("IMG-20261106-WA0001.jpg"), T(2026, 11, 6, 12), "date only (messenger)")
    t.eq(media.name_time("IMG_0001.HEIC"), None, "no date in IMG_0001")
    p = os.path.join(w.root, "clip.mp4")
    sandbox.write(p, sandbox.mp4(T(2026, 2, 3, 4, 5, 6), b"c"))
    t.eq(media.mp4_time(p), T(2026, 2, 3, 4, 5, 6), "creation time of a video (mvhd)")
    files = scan.scan(dev(IPHONE)) if devices.probe(dev(IPHONE)) == "ready" else []
    bl = media.bundles(files)
    keys = {b["key"]: b for b in bl}
    t.eq(sorted(keys), ["DCIM/100APPLE/img_0001", "DCIM/100APPLE/img_0002", "DCIM/100APPLE/img_0003"],
         "iPhone: three bundles, the lone edit file is dropped")
    b1 = keys["DCIM/100APPLE/img_0001"]
    t.eq([f["name"] for f in b1["files"]], ["IMG_0001.HEIC", "IMG_0001.AAE", "IMG_0001.MOV"],
         "HEIC + edit file + Live Photo video in one bundle, the photo first")
    t.ok(b1["live"] and b1["kind"] == "photo", "a Live Photo is a photo")
    t.eq(keys["DCIM/100APPLE/img_0003"]["kind"], "video", "a plain video")
    cam = media.bundles(scan.scan(dev(CAMERA)))
    t.ok(len(cam) == 1 and cam[0]["raw_pair"] and cam[0]["main"]["name"] == "IMG_1000.JPG", "RAW + JPEG pair")
    px = scan.scan(dev(PIXEL))
    rels = [f["rel"] for f in px]
    t.ok(not any("Android/" in r or ".thumbnails" in r for r in rels), "Android/ and .thumbnails are skipped",
         rels)
    t.ok(not any(r.endswith(".pdf") for r in rels), "only photos and videos")
    t.eq(len(px), 5, "five items on the phone")

    # ---- groups and folders ----
    s = settings.load()
    t.eq(s["delete_after"], False, "Delete from device after importing is OFF by default")
    pp = plan.build(dev(PIXEL), px, s=s)
    t.eq([len(g["bundles"]) for g in pp["groups"]], [1, 1, 3], "gap 4 h: Nov 6 / Nov 5 / Nov 1, newest first")
    s2 = dict(s, gap_hours=1)
    t.eq([len(g["bundles"]) for g in plan.build(dev(PIXEL), px, s=s2)["groups"]], [1, 1, 1, 2],
         "gap 1 h splits the noon video off")
    t.eq(plan.folder_name("YYYY-MM-DD Name", T(2026, 11, 1), "Hike"), "2026-11-01 Hike", "folder with a name")
    t.eq(plan.folder_name("YYYY-MM-DD Name", T(2026, 11, 1), ""), "2026-11-01", "folder without a name")
    t.eq(plan.folder_name("YYYY/MM/Name - DD", T(2026, 11, 1), ""), "2026/11/01", "subfolders, name gone")
    t.eq(plan.folder_name("YYYY-MM-DD Name", T(2026, 11, 1), "a/b:c"), "2026-11-01 a_b_c", "unsafe name chars")
    t.raises(ValueError, lambda: settings.save({"pattern": "../x"}), "a pattern with .. is refused")
    tg = plan.targets(pp["groups"][2], s)
    t.eq(tg["photo"], os.path.join(w.pictures, "2026-11-01"), "photos to Pictures/<date>")
    t.eq(tg["video"], os.path.join(w.videos, "2026-11-01"), "videos to Videos/<date>")

    # ---- the Claude gate ----
    env = w.env(CLAUDECODE="1")
    rc, out = cli("--import", "--device", PIXEL, "--yes", env=env)
    t.ok(rc == 1 and safety.GATE_TEXT in out.get("why", ""), "--import refused from an agent session", out)
    rc, out = cli("--plan", "--device", PIXEL, env=env)
    t.ok(rc == 0 and out.get("new") == 5, "--plan works from a Claude session", out)
    t.eq(w.files_under(w.pictures) + w.files_under(w.videos), [], "nothing was copied")
    t.ok(not os.path.exists(os.path.join(state.folder(), "devices.json")), "nothing was remembered")
    os.environ["CLAUDE_X"] = "1"
    t.raises(safety.Refused, lambda: importer.run(dev(PIXEL), pp, s=s), "importer.run refuses in-process too")
    del os.environ["CLAUDE_X"]
    rc, out = cli("--forget", "mtp:Google_Pixel_7_ABC123", "--yes", env=env)
    t.eq(rc, 1, "--forget refused from a Claude session")
    for marker in ("ANTIGRAVITY_AGENT", "AGY_SESSION"):
        rc, out = cli("--import", "--device", PIXEL, "--yes", env=w.env(**{marker: "1"}))
        t.eq(rc, 1, "--import refused from %s" % marker, out)
        os.environ[marker] = "1"
        try:
            t.raises(safety.Refused, lambda: importer.run(dev(PIXEL), pp, s=s), "importer.run refuses under %s" % marker)
        finally:
            os.environ.pop(marker, None)

    # ---- the fence and the stand-in ----
    saved = os.environ.pop("NFUA_IMPORT_GIO")
    t.raises(safety.Refused, gioio.command, "in a harness the real gio is never used")
    os.environ["NFUA_IMPORT_GIO"] = saved
    saved = os.environ.pop("NFUA_IMPORT_FENCE")
    t.raises(safety.Refused, lambda: safety.check_write(w.pictures), "no fence: nothing is written")
    os.environ["NFUA_IMPORT_FENCE"] = saved
    t.raises(safety.Refused, lambda: safety.check_write(os.path.join(sandbox.REAL_HOME, "Pictures")),
             "the real Pictures folder is outside the fence")

    # ---- import from the phone (command line) ----
    rc, out = cli("--import", "--device", PIXEL)
    t.ok(rc == 1 and "--yes" in out.get("why", ""), "--import needs --yes")
    rc, out = cli("--import", "--device", PIXEL, "--yes")
    t.ok(rc == 0 and out.get("imported") == 5 and out.get("failed") == 0, "5 items imported", out)
    got = w.files_under(w.pictures) + ["V:" + x for x in w.files_under(w.videos)]
    t.eq(sorted(got), sorted(["2026-11-01/PXL_20261101_101500123.jpg", "2026-11-01/PXL_20261101_103000456.jpg",
                              "2026-11-05/PXL_20261105_180000000.jpg", "2026-11-06/Screenshot_20261106-090000.png",
                              "V:2026-11-01/PXL_20261101_120000000.mp4"]), "files in their date folders")
    src = w.device_path(PIXEL, "Internal shared storage/DCIM/Camera/PXL_20261101_101500123.jpg")
    dst = os.path.join(w.pictures, "2026-11-01", "PXL_20261101_101500123.jpg")
    t.eq(open(dst, "rb").read(), open(src, "rb").read(), "the copy is the same")
    t.eq(int(os.path.getmtime(dst)), int(os.path.getmtime(src)), "the device's time is kept")
    t.ok(os.path.exists(src), "nothing deleted from the phone (default off)")
    t.ok("remove" not in w.gio_calls(), "gio remove was never called")
    t.ok(not any(".nfua-import-partial" in x for x in w.files_under(w.home)), "no staging folder is left")
    t.ok("notify-send" in w.calls() and "5 items imported" in w.calls(), "a notification when done", w.calls())
    rc, out = cli("--plan", "--device", PIXEL)
    t.ok(out.get("new") == 0 and out.get("selected") == 0 and out.get("last_import"), "nothing new afterwards", out)
    rc, out = cli("--list", "--json")
    rem = {d["id"]: d for d in out.get("remembered", [])}
    t.eq(rem.get("mtp:Google_Pixel_7_ABC123", {}).get("imported"), 5, "--list shows what was imported before")

    # new photo on the phone: only it is new
    t4 = T(2026, 11, 10, 9)
    w.dev_file(PIXEL, "Internal shared storage/DCIM/Camera/PXL_20261110_090000000.jpg", sandbox.jpeg(t4, None, b"p4"), t4)
    rc, out = cli("--plan", "--device", PIXEL)
    t.eq((out.get("new"), out.get("selected")), (1, 1), "one new photo found")
    rc, out = cli("--import", "--device", PIXEL, "--yes")
    t.eq((out.get("imported"), out.get("duplicates")), (1, 0), "only the new one is imported")
    # --all: everything again, all duplicates by content, nothing new on disk
    n_before = len(w.files_under(w.pictures))
    rc, out = cli("--import", "--device", PIXEL, "--all", "--yes")
    t.eq((out.get("imported"), out.get("duplicates")), (0, 6), "--all again: six duplicates, nothing copied twice")
    t.eq(len(w.files_under(w.pictures)), n_before, "no new files")

    # renaming the phone keeps its memory (the id is not the name)
    w.load_volumes()
    w.volumes[0]["name"] = "Alice's Pixel"
    w.save_volumes()
    rc, out = cli("--plan", "--device", "mtp:Google_Pixel_7_ABC123")
    t.eq(out.get("new"), 0, "a renamed phone is still known")

    # ---- the iPhone: locked, then trusted ----
    w.iphone(locked=2, mounted=False)
    rc, out = cli("--plan", "--device", IPHONE)
    t.ok(rc == 1 and out.get("locked") and out.get("why") == "Unlock your phone and tap Trust",
         "a locked iPhone: 'Unlock your phone and tap Trust'", out)
    rc, out = cli("--plan", "--device", IPHONE)
    t.ok(out.get("locked"), "still locked on the second try")
    rc, out = cli("--plan", "--device", IPHONE)
    t.ok(rc == 0 and out.get("new") == 3, "after unlocking: three items", out)
    w.iphone(hide_dcim=1)
    d = dev(IPHONE)
    t.eq(devices.probe(d), "locked", "trusted but locked (no DCIM yet) counts as locked")
    t.eq(devices.probe(d), "ready", "and is ready once unlocked")

    # ---- one iPhone, however GIO shows it ----
    ds = [x for x in devices.discover() if x["kind"] == "iphone"]
    t.eq(len(ds), 1, "the iPhone is listed once (AFC documents + gphoto2 = one phone)")
    t.eq(ds[0]["name"], "Alice's iPhone", "its name from 'Documents on ...'")
    t.eq((ds[0]["uri"], ds[0].get("fallback")), (IPHONE, IPHONE_PTP), "read over afc://UDID/, gphoto2 only as fallback")
    t.ok(not any(x["kind"] == "camera" and "Apple" in x["id"] for x in devices.discover()), "no extra 'camera'")
    for spec in (IPHONE_PTP, IPHONE_DOCS, "gphoto2:Apple_Inc._iPhone_00008110001A2B3C4D5E801E", IPHONE + "DCIM"):
        t.eq((dev(spec) or {}).get("id"), "afc:00008110-001A2B3C4D5E801E", "--device %s finds the iPhone" % spec)
    t.eq(devices.apple_udid("Apple_Inc._iPhone_00008110001A2B3C4D5E801E"), "00008110-001A2B3C4D5E801E",
         "PTP serial -> UDID (dash after 8)")
    t.eq(devices.apple_udid("Apple_Inc._iPad_" + "a" * 40), "a" * 40, "old 40-digit UDID")
    t.eq(devices.apple_udid("Canon_Inc._Canon_EOS_R6"), None, "not Apple")
    d = dev(IPHONE)
    t.eq(devices.probe(d), "ready", "the media root is mounted by itself (GIO lists only Documents)")
    t.eq(d.get("via"), "afc", "read over AFC")
    rels = [f["rel"] for f in scan.scan(d)]
    t.ok(rels and all(r.startswith("DCIM/") for r in rels), "only DCIM is read (PhotoData, Books, Downloads not)", rels)
    # GIO shows only the PTP side (no AFC entry at all): still read over AFC
    vols = w.load_volumes()
    w.volumes = [v for v in vols if v.get("activation_root") != IPHONE_DOCS]
    w.save_volumes()
    only = [x for x in devices.discover() if x["kind"] == "iphone"]
    t.ok(len(only) == 1 and only[0]["id"] == "afc:00008110-001A2B3C4D5E801E", "PTP only: still the iPhone over AFC")
    t.eq(devices.probe(only[0]), "ready", "and readable")
    w.volumes = vols
    w.save_volumes()
    # AFC fails (not a lock): the gphoto2 tree is used when it shows DCIM
    w.set_flags(afc_broken=True)
    d = dev(IPHONE)
    t.eq(devices.probe(d), "locked", "AFC broken + empty PTP tree: the unlock page (no empty import)")
    ptp = w.device_path(IPHONE_PTP, "")
    w.dev_file(IPHONE_PTP, "DCIM/100APPLE/IMG_0500.JPG", sandbox.jpeg(T(2026, 10, 1), None, b"ptp"), T(2026, 10, 1))
    d = dev(IPHONE)
    t.ok(devices.probe(d) == "ready" and d.get("via") == "gphoto2", "AFC broken + PTP shows DCIM: gphoto2 fallback")
    t.eq([f["rel"] for f in scan.scan(d)], ["DCIM/100APPLE/IMG_0500.JPG"], "read from the PTP tree")
    w.set_flags()
    import shutil
    shutil.rmtree(os.path.join(ptp, "DCIM"))

    # a picture with the same name but other content already in Pictures: (2) for the whole bundle
    g = os.path.join(w.pictures, "2026-10-20")
    sandbox.write(os.path.join(g, "IMG_0001.HEIC"), b"another picture")
    # the same content as IMG_0002.JPG already somewhere in Pictures under another name
    sandbox.write(os.path.join(w.pictures, "old", "copy-of-0002.jpg"),
                  open(w.device_path(IPHONE, "DCIM/100APPLE/IMG_0002.JPG"), "rb").read())
    rc, out = cli("--import", "--device", IPHONE, "--yes")
    t.ok(out.get("imported") == 2 and out.get("duplicates") == 1, "iPhone: 2 imported, 1 already on this PC", out)
    names = sorted(os.listdir(g))
    t.eq(names, ["IMG_0001 (2).AAE", "IMG_0001 (2).HEIC", "IMG_0001 (2).MOV", "IMG_0001.HEIC"],
         "Live Photo pair kept together, one number for the bundle, nothing overwritten")
    t.eq(os.listdir(os.path.join(w.videos, "2026-10-20")), ["IMG_0003.MOV"], "the plain video to Videos")
    t.ok(not os.path.exists(os.path.join(g, "IMG_0002.JPG")), "the duplicate was not copied")

    # the formats of a real iPhone roll: ProRAW DNG, PNG screenshots, HEIC + Live MOV + AAE, an
    # edited copy (IMG_E...) and its original's edit file (IMG_O...AAE)
    t5 = T(2026, 10, 25, 11)
    for rel, data in (("DCIM/102APPLE/IMG_0200.DNG", b"II*\x00\x08\x00\x00\x00dng" * 40),
                      ("DCIM/102APPLE/IMG_0201.PNG", b"\x89PNG\r\n\x1a\niphone shot" * 20),
                      ("DCIM/102APPLE/IMG_0202.HEIC", sandbox.heic(t5 + 60, b"h202")),
                      ("DCIM/102APPLE/IMG_0202.MOV", sandbox.mp4(t5 + 60, b"m202")),
                      ("DCIM/102APPLE/IMG_0202.AAE", b"<plist>202</plist>"),
                      ("DCIM/102APPLE/IMG_E0203.HEIC", sandbox.heic(t5 + 120, b"e203")),
                      ("DCIM/102APPLE/IMG_O0203.AAE", b"<plist>o203</plist>")):
        w.dev_file(IPHONE, rel, data, t5)
    rc, out = cli("--plan", "--device", IPHONE_PTP)
    t.ok(rc == 0 and out.get("new") == 4, "the AutoPlay URI (gphoto2) plans the iPhone: 4 new", out)
    bks = {b["key"]: b for g in out.get("groups", []) for b in g["bundles"]}
    t.eq(sorted(k.rsplit("/", 1)[-1] for k in bks if k.startswith("DCIM/102APPLE")),
         ["img_0200", "img_0201", "img_0202", "img_e0203"], "DNG, PNG, Live Photo, edited HEIC; the lone IMG_O AAE is left")
    t.eq(bks["DCIM/102APPLE/img_0202"]["files"], ["DCIM/102APPLE/IMG_0202.HEIC", "DCIM/102APPLE/IMG_0202.AAE",
                                                   "DCIM/102APPLE/IMG_0202.MOV"], "HEIC + AAE + MOV travel together")
    rc, out = cli("--import", "--device", "gphoto2:Apple_Inc._iPhone_00008110001A2B3C4D5E801E", "--yes")
    t.eq((out.get("imported"), out.get("failed")), (4, 0), "the old gphoto2 id imports them over AFC")
    g2 = os.path.join(w.pictures, "2026-10-25")
    t.eq(sorted(os.listdir(g2)), ["IMG_0200.DNG", "IMG_0201.PNG", "IMG_0202.AAE", "IMG_0202.HEIC", "IMG_0202.MOV",
                                  "IMG_E0203.HEIC"], "all in Pictures, the Live pair side by side")

    # ---- delete after importing: only after a verified copy ----
    w.set_flags(short=["store_00010001/DCIM/100CANON/IMG_1000.CR3"])
    rc, out = cli("--import", "--device", CAMERA, "--delete", "--yes")
    t.ok(out.get("failed") == 1 and out.get("deleted") == 0, "a short copy fails the bundle", out)
    t.ok(os.path.exists(w.device_path(CAMERA, "store_00010001/DCIM/100CANON/IMG_1000.CR3")) and
         os.path.exists(w.device_path(CAMERA, "store_00010001/DCIM/100CANON/IMG_1000.JPG")),
         "and nothing of it is deleted from the camera")
    t.eq(w.files_under(os.path.join(w.pictures, "2026-09-03")) if os.path.isdir(os.path.join(w.pictures, "2026-09-03"))
         else [], [], "no half bundle is left in Pictures")
    w.set_flags(differ=["store_00010001/DCIM/100CANON/IMG_1000.JPG"])
    rc, out = cli("--import", "--device", CAMERA, "--delete", "--yes")
    t.ok(out.get("imported") == 1 and out.get("deleted") == 0 and out.get("kept_on_device") == 1,
         "the device's file reads back different: imported, but kept on the camera", out)
    t.ok(os.path.exists(w.device_path(CAMERA, "store_00010001/DCIM/100CANON/IMG_1000.CR3")), "camera files still there")
    w.set_flags()
    w.dev_file(CAMERA, "store_00010001/DCIM/100CANON/IMG_1001.JPG", sandbox.jpeg(T(2026, 9, 3, 9), None, b"c2"),
               T(2026, 9, 3, 9))
    rc, out = cli("--import", "--device", CAMERA, "--delete", "--all", "--yes")
    t.ok(out.get("deleted") == 2 and out.get("imported") == 1 and out.get("duplicates") == 1,
         "verified: the new photo and the earlier copy are deleted from the camera", out)
    t.eq(os.listdir(w.device_path(CAMERA, "store_00010001/DCIM/100CANON")), [], "the camera folder is empty")
    t.ok(os.path.exists(os.path.join(w.pictures, "2026-09-03", "IMG_1001.JPG")), "and the photo is on the PC")

    # ---- AUD-48: durable fsync + dest digest re-read strictly prior to source deletion ----
    import errno as _errno
    import stat as _stat
    aud_src = os.path.join(w.root, "aud48-src")
    aud_file = os.path.join(aud_src, "DCIM", "100TEST", "IMG_9001.JPG")
    sandbox.write(aud_file, sandbox.jpeg(T(2026, 9, 4, 10), None, b"aud48-ok"), T(2026, 9, 4, 10))
    d_aud = dev(aud_src)
    p_aud, _ = listing.make_plan(d_aud, all_items=True)
    events = []
    orig_fsync = os.fsync
    orig_sha = importer.sha256_file
    orig_rm = importer.remove_source

    def spy_fsync(fd):
        events.append(("fsync", fd, _stat.S_ISDIR(os.fstat(fd).st_mode)))
        return orig_fsync(fd)

    def spy_sha(path):
        events.append(("sha256", path))
        return orig_sha(path)

    def spy_rm(dv, f):
        events.append(("remove", f["rel"]))
        return orig_rm(dv, f)

    os.fsync = spy_fsync
    importer.sha256_file = spy_sha
    importer.remove_source = spy_rm
    try:
        res_aud = importer.run(d_aud, p_aud, delete=True, st=state.State())
    finally:
        os.fsync = orig_fsync
        importer.sha256_file = orig_sha
        importer.remove_source = orig_rm
    t.eq((res_aud["imported"], res_aud["deleted"]), (1, 1), "AUD-48: durable import + delete succeeded", res_aud)
    rm_pos = next(i for i, ev in enumerate(events) if ev[0] == "remove")
    pre_fsyncs = [(i, ev[2]) for i, ev in enumerate(events[:rm_pos]) if ev[0] == "fsync"]
    final_dest = os.path.join(w.pictures, "2026-09-04", "IMG_9001.JPG")
    dest_sha_idxs = [i for i, ev in enumerate(events) if ev == ("sha256", final_dest)]
    t.ok(any(not is_dir for _, is_dir in pre_fsyncs) and any(is_dir for _, is_dir in pre_fsyncs),
         "AUD-48: file and parent dir os.fsync calls occur strictly prior to remove_source", events[:rm_pos + 1])
    t.ok(dest_sha_idxs and pre_fsyncs[-1][0] < dest_sha_idxs[-1] < rm_pos,
         "AUD-48: destination digest re-read occurs after fsync and strictly prior to remove_source",
         events[:rm_pos + 1])

    # destination digest mismatch aborts source deletion
    aud_file2 = os.path.join(aud_src, "DCIM", "100TEST", "IMG_9002.JPG")
    sandbox.write(aud_file2, sandbox.jpeg(T(2026, 9, 4, 11), None, b"aud48-mismatch"), T(2026, 9, 4, 11))
    d_aud2 = dev(aud_src)
    p_aud2, _ = listing.make_plan(d_aud2, all_items=True)
    rm_calls = []

    def bad_dest_sha(path):
        if importer.STAGE not in path and path.endswith("IMG_9002.JPG"):
            return "0" * 64
        return orig_sha(path)

    importer.sha256_file = bad_dest_sha
    importer.remove_source = lambda dv, f: rm_calls.append(f["rel"])
    try:
        res_bad = importer.run(d_aud2, p_aud2, delete=True, st=state.State())
    finally:
        importer.sha256_file = orig_sha
        importer.remove_source = orig_rm
    t.ok(res_bad["deleted"] == 0 and res_bad["kept_on_device"] == 1 and not rm_calls,
         "AUD-48: destination digest mismatch keeps source on device", res_bad)
    t.ok(os.path.exists(aud_file2), "AUD-48: source file preserved on mismatch")

    # _fsync_dir ignores EINVAL (unsupported fs) cleanly, propagates EIO
    def einval_fsync(_fd):
        raise OSError(_errno.EINVAL, "Invalid argument")

    def eio_fsync(_fd):
        raise OSError(_errno.EIO, "Input/output error")

    os.fsync = einval_fsync
    try:
        importer._fsync_dir(w.pictures)
        t.ok(True, "AUD-48: _fsync_dir ignores EINVAL cleanly")
    finally:
        os.fsync = orig_fsync

    os.fsync = eio_fsync
    try:
        try:
            importer._fsync_dir(w.pictures)
            t.ok(False, "AUD-48: _fsync_dir propagates EIO")
        except OSError as e:
            t.eq(e.errno, _errno.EIO, "AUD-48: _fsync_dir raised EIO")
    finally:
        os.fsync = orig_fsync

    # ---- the memory card (udisks, local) with groups chosen ----
    rc, out = cli("--plan", "--device", w.card)
    t.ok(out.get("new") == 3 and len(out.get("groups", [])) == 1, "card: 3 items in one group", out)
    settings.save({"pattern": "YYYY/YYYY-MM-DD Name", "gap_hours": 0})
    d = dev(w.card)
    p, _ = listing.make_plan(d)
    p["groups"][0]["name"] = "Beach"
    st = state.State()
    res = importer.run(d, p, st=st)
    t.ok(res["done"] and res["imported"] == 3, "card imported in-process", res)
    t.ok(os.path.isfile(os.path.join(w.pictures, "2026", "2026-08-15 Beach", "DSC00001.JPG")) and
         os.path.isfile(os.path.join(w.videos, "2026", "2026-08-15 Beach", "C0001.MP4")),
         "the group's name and the pattern's subfolder")
    t.ok(os.path.isfile(os.path.join(w.card, "DCIM", "101MSDCF", "DSC00001.JPG")), "card left as it was")
    t.eq(media.exif(open(os.path.join(w.card, "DCIM", "101MSDCF", "DSC00001.JPG"), "rb").read())["time"],
         T(2026, 8, 15, 14), "the card photo's date came from EXIF")
    rc, out = cli("--forget", "uuid:" + sandbox.CARD_UUID, "--yes")
    rc, out = cli("--plan", "--device", w.card)
    t.eq(out.get("new"), 3, "--forget: the card's items count as new again")
    rc, out = cli("--import", "--device", w.card, "--yes")
    t.eq((out.get("imported"), out.get("duplicates")), (0, 3), "and are still found as duplicates")

    # ---- cancel ----
    import threading
    ev = threading.Event()
    ev.set()
    d = dev(PIXEL)
    p, _ = listing.make_plan(d, all_items=True)
    res = importer.run(d, p, cancel=ev)
    t.ok(res["cancelled"] and res["imported"] == 0, "cancel before the first item")

    # ---- hardening: URL-encoded traversal and symlink skipping ----
    for bad_uri in (
        "mtp://Phone/DCIM/%2f..%2fpwn.jpg",
        "mtp://Phone/DCIM/foo%5cbar.jpg",
        "mtp://Phone/DCIM/bad%00.jpg",
        "mtp://Phone/DCIM/..",
        "mtp://Phone/DCIM/.",
    ):
        t.raises(ValueError, lambda u=bad_uri: gioio.basename(u), "gioio.basename rejects %s" % bad_uri)
    t.eq(gioio.basename("mtp://Phone/DCIM/IMG%200001.JPG"), "IMG 0001.JPG", "gioio.basename decodes safe names")

    orig_list_dir = gioio.list_dir
    try:
        def fake_list_dir(uri):
            return [
                {"uri": "mtp://Phone/DCIM/%2f..%2f..%2fpwn.jpg", "name": "pwn.jpg", "size": 10, "dir": False, "mtime": 1},
                {"uri": "mtp://Phone/DCIM/%2e%2e/escape.jpg", "name": "escape.jpg", "size": 10, "dir": False, "mtime": 1},
                {"uri": "mtp://Phone/DCIM/bad%5cslash.jpg", "name": "bad\\slash.jpg", "size": 10, "dir": False, "mtime": 1},
                {"uri": "mtp://Phone/DCIM/IMG_SAFE.JPG", "name": "IMG_SAFE.JPG", "size": 10, "dir": False, "mtime": 1},
            ]
        gioio.list_dir = fake_list_dir
        scanned = scan.walk_gio("mtp://Phone/")
        t.eq([x["rel"] for x in scanned], ["DCIM/IMG_SAFE.JPG"], "walk_gio skips URL-encoded traversal entries")
    finally:
        gioio.list_dir = orig_list_dir

    sym_dir = os.path.join(w.root, "sym-card")
    os.makedirs(os.path.join(sym_dir, "DCIM"), exist_ok=True)
    real_img = os.path.join(sym_dir, "DCIM", "REAL_01.JPG")
    outside_img = os.path.join(w.root, "outside_secret.jpg")
    sandbox.write(real_img, sandbox.jpeg(T(2026, 9, 5, 10), None, b"real"), T(2026, 9, 5, 10))
    sandbox.write(outside_img, sandbox.jpeg(T(2026, 9, 5, 11), None, b"secret"), T(2026, 9, 5, 11))
    sym_link = os.path.join(sym_dir, "DCIM", "SYM_01.JPG")
    os.symlink(outside_img, sym_link)
    local_scanned = scan.walk_local(sym_dir)
    t.eq([x["name"] for x in local_scanned], ["REAL_01.JPG"], "walk_local skips symlinked files")
    t.raises(OSError, lambda: importer.sha256_file(sym_link), "sha256_file refuses symlinks via O_NOFOLLOW")
    t.raises(OSError, lambda: importer.copy_one({"path": sym_dir}, {"path": sym_link}, os.path.join(w.root, "sym_copy.jpg")),
             "copy_one refuses symlink source via O_NOFOLLOW")

    # ---- P0-01: folder import self-duplicate & same-file delete protection ----
    # 1) Folder inside Pictures with delete=True must NOT match itself and delete the only copy
    p01_dump = os.path.join(w.pictures, "CardDump")
    p01_src = os.path.join(p01_dump, "IMG_P001.JPG")
    p01_bytes = sandbox.jpeg(T(2026, 9, 6, 10), None, b"p01-card-dump")
    sandbox.write(p01_src, p01_bytes, T(2026, 9, 6, 10))
    d_p01 = dev(p01_dump)
    p_p01, _ = listing.make_plan(d_p01, all_items=True)
    res_p01 = importer.run(d_p01, p_p01, s=settings.load(), delete=True, st=state.State())
    p01_dst = os.path.join(w.pictures, "2026", "2026-09-06", "IMG_P001.JPG")
    t.eq((res_p01["imported"], res_p01["duplicates"], res_p01["deleted"], res_p01["failed"]),
         (1, 0, 1, 0), "P0-01: folder inside Pictures is imported (not self-matched as duplicate)", res_p01)
    t.ok(os.path.isfile(p01_dst) and open(p01_dst, "rb").read() == p01_bytes,
         "P0-01: imported copy exists with intact bytes after source deletion")

    # 2) Folder whose file is already recorded in hashes.json at the same path
    p01_same = os.path.join(w.pictures, "2026", "2026-09-07")
    p01_same_file = os.path.join(p01_same, "IMG_P002.JPG")
    p01_same_bytes = sandbox.jpeg(T(2026, 9, 7, 11), None, b"p01-same-folder")
    sandbox.write(p01_same_file, p01_same_bytes, T(2026, 9, 7, 11))
    st_p01 = state.State()
    p01_same_sha = importer.sha256_file(p01_same_file)
    st_p01.add_hash(p01_same_sha, p01_same_file, len(p01_same_bytes))
    t.eq(st_p01.known(p01_same_sha, skip={os.path.realpath(p01_same_file)}), None,
         "P0-01: State.known skips normalized realpath of source file")
    d_same = dev(p01_same)
    p_same, _ = listing.make_plan(d_same, all_items=True)
    res_same = importer.run(d_same, p_same, s=settings.load(), delete=False, st=st_p01)
    t.eq((res_same["imported"], res_same["duplicates"]), (1, 0),
         "P0-01: re-importing destination folder skips self in hashes.json and SizeIndex", res_same)
    t.ok(os.path.isfile(p01_same_file) and os.path.isfile(os.path.join(p01_same, "IMG_P002 (2).JPG")),
         "P0-01: both original and numbered copy present when delete=False")

    # 3) Overlapping symlinked root / realpath skip propagation in SizeIndex & State.known
    real_pics = os.path.join(w.root, "real-pics")
    sym_pics = os.path.join(w.root, "sym-pics")
    os.makedirs(real_pics, exist_ok=True)
    os.symlink(real_pics, sym_pics)
    sym_dump = os.path.join(real_pics, "SymDump")
    sym_src = os.path.join(sym_dump, "IMG_SYM_OVERLAP.JPG")
    sym_bytes = sandbox.jpeg(T(2026, 9, 8, 12), None, b"p01-sym-overlap")
    sandbox.write(sym_src, sym_bytes, T(2026, 9, 8, 12))
    sym_alias_src = os.path.join(sym_pics, "SymDump", "IMG_SYM_OVERLAP.JPG")
    sym_sha = importer.sha256_file(sym_src)
    idx_sym = importer.SizeIndex([sym_pics])
    t.eq(idx_sym.find(len(sym_bytes), sym_sha, skip={sym_alias_src}), None,
         "P0-01: SizeIndex.find skips matching file across symlinked root / unnormalized skip")
    st_sym = state.State()
    st_sym.add_hash(sym_sha, sym_alias_src, len(sym_bytes))
    t.eq(st_sym.known(sym_sha, skip={os.path.realpath(sym_src)}), None,
         "P0-01: State.known normalizes symlinked stored path against realpath skip")
    s_sym = dict(settings.load(), pictures=sym_pics)
    d_sym = dev(os.path.join(sym_pics, "SymDump"))
    p_sym, _ = listing.make_plan(d_sym, all_items=True, s=s_sym)
    res_sym = importer.run(d_sym, p_sym, s=s_sym, delete=True, st=st_sym)
    sym_dst = os.path.join(real_pics, "2026", "2026-09-08", "IMG_SYM_OVERLAP.JPG")
    t.eq((res_sym["imported"], res_sym["duplicates"], res_sym["deleted"]), (1, 0, 1),
         "P0-01: symlinked Pictures import succeeds without self-duplicate deletion", res_sym)
    t.ok(os.path.isfile(sym_dst) and open(sym_dst, "rb").read() == sym_bytes,
         "P0-01: symlinked Pictures destination file intact")

    # 4) Verify skip={os.path.realpath(f["path"])} is propagated for folder, empty for non-folder
    prop_dir = os.path.join(w.root, "prop-src")
    prop_file = os.path.join(prop_dir, "IMG_PROP.JPG")
    sandbox.write(prop_file, sandbox.jpeg(T(2026, 9, 9, 8), None, b"p01-prop"), T(2026, 9, 9, 8))
    d_prop = dev(prop_dir)
    p_prop, _ = listing.make_plan(d_prop, all_items=True)
    seen_skips = []
    orig_find = importer.SizeIndex.find
    orig_known = state.State.known

    def spy_known(self, digest, skip=()):
        seen_skips.append(("known", skip))
        return orig_known(self, digest, skip=skip)

    def spy_find(self, size, digest, skip=()):
        seen_skips.append(("find", skip))
        return orig_find(self, size, digest, skip=skip)

    state.State.known = spy_known
    importer.SizeIndex.find = spy_find
    try:
        importer.run(d_prop, p_prop, s=settings.load(), st=state.State())
        t.eq(seen_skips, [("known", {os.path.realpath(prop_file)}), ("find", {os.path.realpath(prop_file)})],
             "P0-01: folder import propagates normalized realpath skip to st.known and sizes.find")
        seen_skips.clear()
        d_card_prop = dev(w.card)
        p_card_prop, _ = listing.make_plan(d_card_prop, all_items=True)
        importer.run(d_card_prop, p_card_prop, s=settings.load(), st=state.State())
        t.ok(seen_skips and all(sk == () for _, sk in seen_skips),
             "P0-01: non-folder device passes empty skip", seen_skips)
    finally:
        state.State.known = orig_known
        importer.SizeIndex.find = orig_find

    # 5) _verify_before_delete hard-refuses identical / hardlinked / symlink-equal files & handles OSError
    hl_dir = os.path.join(w.root, "hl-src")
    hl_src = os.path.join(hl_dir, "IMG_HL.JPG")
    hl_dup = os.path.join(w.pictures, "hl-existing.jpg")
    hl_bytes = sandbox.jpeg(T(2026, 9, 10, 9), None, b"p01-hardlink")
    sandbox.write(hl_src, hl_bytes, T(2026, 9, 10, 9))
    os.link(hl_src, hl_dup)
    hl_sha = importer.sha256_file(hl_src)
    t.eq(importer._verify_before_delete({"kind": "folder"}, [[{"path": hl_src}, "", hl_sha, None, hl_src]]),
         (False, "destination is identical to source"),
         "P0-01: _verify_before_delete refuses exact same path")
    t.eq(importer._verify_before_delete({"kind": "folder"}, [[{"path": sym_src}, "", sym_sha, None, sym_alias_src]]),
         (False, "destination is identical to source"),
         "P0-01: _verify_before_delete refuses symlink-aliased identical realpath")
    t.eq(importer._verify_before_delete({"kind": "folder"}, [[{"path": hl_src}, "", hl_sha, hl_dup]]),
         (False, "destination is identical to source"),
         "P0-01: _verify_before_delete refuses hardlink samefile")
    t.eq(importer._same_local_file(os.path.join(w.root, "no-such-a"), os.path.join(w.root, "no-such-b")),
         False, "P0-01: _same_local_file handles missing files safely")
    d_hl = dev(hl_dir)
    p_hl, _ = listing.make_plan(d_hl, all_items=True)
    res_hl = importer.run(d_hl, p_hl, s=settings.load(), delete=True, st=state.State())
    t.eq((res_hl["deleted"], res_hl["kept_on_device"]), (0, 1),
         "P0-01: hardlinked duplicate in Pictures refuses source deletion", res_hl)
    t.ok(any("destination is identical to source" in e["why"] for e in res_hl["errors"]),
         "P0-01: hardlink refusal records clear reason", res_hl["errors"])
    t.ok(os.path.isfile(hl_src) and os.path.isfile(hl_dup),
         "P0-01: hardlinked source and existing file both preserved")

    # ---- the hooks ----
    rc, out = cli("--status")
    t.eq(rc, 0, "--status works with the window closed")
    r = subprocess.run(RUN + ["--set", "gap_hours=2"], capture_output=True, text=True, env=w.env())
    t.eq(r.returncode, 0, "--set gap_hours=2")
    t.eq(settings.load()["gap_hours"], 2, "saved")
    r = subprocess.run(RUN + ["--set", "pattern=a/../b"], capture_output=True, text=True, env=w.env())
    t.ok(r.returncode != 0, "--set refuses a bad pattern")
    t.ok("calls.log" and "list" in w.gio_calls(), "every device read went through the stand-in gio")
finally:
    w.close()
t.eq(sandbox.fingerprint(), before, "the real state, Pictures and Videos are unchanged")
sys.exit(t.finish())
