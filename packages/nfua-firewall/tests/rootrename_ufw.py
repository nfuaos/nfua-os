"""Real ufw (tests/sandbox.py: own namespaces, throwaway /etc/ufw) proves that a rule which uses an app
profile keeps working when install.py --root-rename renames the profile FILES win10fw-* -> nfua-fw-*:
ufw rules name the profile's [section], never its file.

    python3 tests/rootrename_ufw.py WORK BEFORE_DIR AFTER_DIR

BEFORE_DIR / AFTER_DIR: copies of the fake root's /etc/ufw/applications.d before and after the rename.
Prints one line per check ("ok ..." / "FAIL ..."); exit 1 when any failed.
"""
import glob
import os
import shutil
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import sandbox  # noqa: E402

work, before, after = sys.argv[1:4]
bad = 0


def check(ok, what, detail=""):
    global bad
    print(("ok   " if ok else "FAIL ") + what + ("" if ok else "  [%s]" % detail.strip()[:400]))
    bad += 0 if ok else 1


def use(folder):
    apps = os.path.join(work, "etc_ufw", "applications.d")
    for f in glob.glob(os.path.join(apps, "*")):
        os.unlink(f)
    for f in glob.glob(os.path.join(folder, "*")):
        shutil.copy(f, apps)


sb = sandbox.Sandbox(work, profiles=False)
try:
    use(before)
    rc, out, err = sb.run(["/usr/sbin/ufw", "allow", "in", "on", "enp1s0", "to", "any", "app", "qBittorrent"])
    check(rc == 0, "before the rename: a rule for the app qBittorrent is added (profile file win10fw-qbittorrent)", out + err)
    rc, out, err = sb.run(["/usr/sbin/ufw", "allow", "in", "on", "enp1s0", "from", "10.1.2.0/24", "to", "any",
                           "app", "File and Printer Sharing"])
    check(rc == 0, "before the rename: a rule for File and Printer Sharing is added", out + err)
    use(after)
    rc, out, err = sb.run(["/usr/sbin/ufw", "app", "list"])
    check(rc == 0 and "Duplicate" not in out + err, "after: ufw app list, no section seen twice", out + err)
    for app in ("qBittorrent", "File and Printer Sharing", "Network Discovery", "Steam Remote Play",
                "Steam LAN Transfers", "NFUA Phone Link"):
        check(app in out, "after: the profile %r is still known" % app, out)
    rc, out, err = sb.run(["/usr/sbin/ufw", "app", "info", "qBittorrent"])
    check(rc == 0 and "52145" in out, "after: ufw app info qBittorrent has its ports", out + err)
    rc, out, err = sb.run(["/usr/sbin/ufw", "show", "added"])
    check(rc == 0 and "app qBittorrent" in out and "File and Printer Sharing" in out,
          "after: both rules are still there, by app name", out + err)
    rc, out, err = sb.run(["/usr/sbin/ufw", "app", "update", "qBittorrent"])
    check(rc == 0 and "Duplicate" not in out + err, "after: ufw app update qBittorrent finds its profile", out + err)
    rc, out, err = sb.run(["/usr/sbin/ufw", "delete", "allow", "in", "on", "enp1s0", "to", "any", "app", "qBittorrent"])
    rc2, out2, err2 = sb.run(["/usr/sbin/ufw", "show", "added"])
    check(rc == 0 and ("updated" in out.lower() or "deleted" in out.lower()) and "qBittorrent" not in out2,
          "after: the rule is deleted by app name (the profile resolves)", out + err + out2)
finally:
    sb.close()
sys.exit(1 if bad else 0)
