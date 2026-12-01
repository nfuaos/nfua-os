#!/usr/bin/env python3
"""The package (NFUA OS M3 wave 2, contract K1): `install.py --system --destdir DIR` into a fresh folder with a fresh
HOME (nfua_common.testing.stage: exit 0, nothing in HOME, the real /usr, /etc and the real home's install folders
unchanged, the layout lint): built from the source with CMake in DIR's scratch folder with the installed paths baked
in (the app folder for tools/bridge.py and NFUA Startup next to it, the packaged library's protected list, the
packaged PMU helper), the GPU helper next to the program, the PMU helper in /usr/libexec/nfua, the wrapper, the menu
entry and login entry with the package's command, the icons of icons/app byte for byte. The postinst fragment gives
the PMU helper cap_perfmon=ep on configure (a stand-in setcap; a failing or missing setcap never fails the install).
The user build keeps this checkout's paths, and the user install (install, --status, --switch, --undo) writes and
prints exactly what it did before (tests/userinstall.py)."""
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import BIN, ROOT, check, summary  # noqa: E402
sys.path.insert(0, ROOT)
import libpath  # noqa: E402,F401  (the library)
from nfua_common import packaging  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
import userinstall  # noqa: E402

APP = "nfua-taskmgr"
LIB = "/usr/lib/nfua/" + APP
PMU = "/usr/libexec/nfua/nfua-taskmgr-gpu-pmu"
LOCAL_PMU = "/usr/local/libexec/nfua-taskmgr/nfua-taskmgr-gpu-pmu"
AUTO = "/etc/xdg/xdg-nfua/autostart/%s.desktop" % APP
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)


class Bridge:
    """nfua_common.testing.check.Checks' calls on this suite's harness (check / summary)."""
    def eq(self, a, b, name, detail=""):
        return check(name, a == b, detail or (a, b))

    def ok(self, cond, name, detail=""):
        return check(name, cond, detail)


def u16(text):
    """A QStringLiteral's bytes in the program (UTF-16)."""
    return text.encode("utf-16-le")


def stripped(path):
    """The program's bytes after the pipeline's strip (debug sections hold the build's source paths)."""
    with tempfile.TemporaryDirectory(prefix="tm-strip.") as tmp:
        out = os.path.join(tmp, "x")
        r = subprocess.run(["strip", "--remove-section=.comment", "--remove-section=.note", "-o", out, path],
                           capture_output=True)
        return open(out, "rb").read() if r.returncode == 0 else b""


def strings(path):
    with open(path, "rb") as f:
        return f.read()


def keys(text):
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def main():
    t = Bridge()
    run = stage.run(os.path.join(ROOT, "install.py"), timeout=1200)
    must = ["/usr/bin/" + APP, LIB + "/" + APP, LIB + "/nfua-taskmgr-gpu", LIB + "/libpath.py", LIB + "/tools/bridge.py",
            PMU, "/usr/share/applications/%s.desktop" % APP, AUTO]
    must += ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP) for z in SIZES]
    rep = stage.check(t, run, arch="amd64", must=must, autostart=[APP])
    staged = set(run.staged)
    if run.rc == 0:
        import install
        d = run.dest
        check("the three programs are the only ELF files", sorted(rep.get("elf") or []) ==
              sorted([LIB + "/" + APP, LIB + "/nfua-taskmgr-gpu", PMU]), rep.get("elf"))
        check("built in this run with CMake (Unix Makefiles: the builder tree has no ninja)",
              "build: cmake -S" in run.out and "Unix Makefiles" in run.out, run.out[-300:])
        check("nothing else is staged", sorted(staged) == sorted(must), sorted(staged - set(must)))
        check("the wrapper runs the installed program", open(d + "/usr/bin/" + APP).read()
              == '#!/bin/sh\nexec %s/%s "$@"\n' % (LIB, APP))
        for p in (LIB + "/" + APP, LIB + "/nfua-taskmgr-gpu", PMU):
            check("%s: mode 755" % p, oct(os.stat(d + p).st_mode & 0o777) == "0o755")
        prog = strings(d + LIB + "/" + APP)
        check("the program looks for the packaged PMU helper", PMU.encode() + b"\0" in prog)
        check("  and not for the user install's /usr/local one", LOCAL_PMU.encode() not in prog)
        check("the program's bridge is the installed tools/bridge.py (TM_SOURCE_DIR baked in)",
              u16(LIB + "/tools/bridge.py") in prog)
        check("the protected list comes from the packaged library (/usr/lib/python3/dist-packages)",
              u16("/usr/lib/python3/dist-packages") in prog and u16("/nfua_common/data/protected.txt") in prog)
        shipped = stripped(d + LIB + "/" + APP)
        check("stripped as the pipeline ships it: no path of this checkout is left, no library next to the app folder",
              shipped and not any(x in shipped for x in (os.path.realpath(ROOT).encode(), u16(os.path.realpath(ROOT)),
                                                         u16("/../nfua-common"))))
        menu = open(d + "/usr/share/applications/%s.desktop" % APP).read()
        check("the menu entry is the user install's text with the package's command",
              menu == install.LAUNCHER.replace(install.EXE, APP), menu)
        m = keys(menu)
        check("menu entry: Exec / TryExec / Icon / class", (m.get("Exec"), m.get("TryExec"), m.get("Icon"),
              m.get("StartupWMClass")) == (APP + " --show", APP, APP, APP), m)
        a = keys(open(d + AUTO).read())
        check("login entry: kept ready (--resident), NFUA session keys", (a.get("Exec"), a.get("OnlyShowIn"), a.get("NoDisplay"))
              == (APP + " --resident", "XFCE;", "true"), a)
        check("  its comment names the package's default key, not this PC's Alt+X",
              "Ctrl+Shift+Esc" in a.get("Comment", "") and "Alt+X" not in a.get("Comment", ""), a.get("Comment"))
        icons = os.path.join(ROOT, "icons", "app")
        for z in SIZES:
            check("icon %d is icons/app byte for byte" % z,
                  strings(d + "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP))
                  == strings(os.path.join(icons, "app-taskmgr_%d.png" % z)))
        check("no scratch folder left in DESTDIR", not os.path.exists(os.path.join(d, ".nfua-build")))
    run.cleanup()

    # the user build (this checkout's defaults) keeps its own paths: the /usr/local PMU helper, the checkout's bridge
    user = strings(BIN)
    check("the user build still looks for the /usr/local PMU helper (this PC unchanged)", LOCAL_PMU.encode() + b"\0" in user)
    check("  and has no packaged path baked in", PMU.encode() not in user and u16("/usr/lib/nfua/nfua-taskmgr") not in user
          and u16("/usr/lib/python3/dist-packages") not in user)
    check("  its bridge and library are next to the checkout it was built from",
          u16("/tools/bridge.py") in user and u16("/../nfua-common") in user)

    # package.toml (K2) and the postinst fragment
    rep2 = packaging.check_repo(ROOT)
    check("packaging/package.toml passes the K2 check", rep2["problems"] == [], rep2["problems"])
    check("  the postinst fragment is found", "postinst" in (rep2.get("scripts") or []), rep2.get("scripts"))
    data = rep2["data"]["package"] if "package" in rep2["data"] else rep2["data"]
    check("  Depends has libcap2-bin (setcap in postinst) and the Qt / xcb libraries",
          {"libcap2-bin", "libqt6widgets6", "libqt6dbus6", "libxcb1", "libxau6"} <= set(data.get("depends", [])), data.get("depends"))
    check("  a [[hotkey]] Ctrl+Shift+Esc runs the package's command",
          [(h.get("key"), h.get("command")) for h in rep2["data"].get("hotkey", [])] == [("<Primary><Shift>Escape", APP)],
          rep2["data"].get("hotkey"))
    frag = open(os.path.join(ROOT, "packaging", "postinst")).read()
    check("the fragment has no #! line (the pipeline adds #!/bin/sh and set -e)", not frag.startswith("#!"))
    check("  sh -n", subprocess.run(["sh", "-n", "-c", frag]).returncode == 0)
    with tempfile.TemporaryDirectory(prefix="tm-postinst.") as tmp:
        helper = os.path.join(tmp, "nfua-taskmgr-gpu-pmu")
        open(helper, "w").write("stand-in\n")
        script = os.path.join(tmp, "postinst")
        open(script, "w").write("#!/bin/sh\nset -e\n" + frag.replace(PMU, helper))
        bins = os.path.join(tmp, "bin")
        os.makedirs(bins)
        log = os.path.join(tmp, "setcap.log")

        def standin(rc):
            with open(os.path.join(bins, "setcap"), "w") as f:
                f.write('#!/bin/sh\necho "$@" >> %s\nexit %d\n' % (log, rc))
            os.chmod(os.path.join(bins, "setcap"), 0o755)

        def post(*args, path=None):
            r = subprocess.run(["/bin/sh", script] + list(args), capture_output=True, text=True,
                               env={"PATH": path or bins})
            calls = open(log).read() if os.path.exists(log) else ""
            if os.path.exists(log):
                os.remove(log)
            return r.returncode, r.stderr, calls

        standin(0)
        rc, err, calls = post("configure", "1.0")
        check("postinst configure: setcap cap_perfmon=ep on the helper, exit 0", rc == 0 and calls == "cap_perfmon=ep %s\n" % helper,
              (rc, err, calls))
        for other in ("abort-upgrade", "abort-remove", "triggered"):
            rc, err, calls = post(other, "1.0")
            check("postinst %s: nothing is done" % other, rc == 0 and calls == "", (rc, err, calls))
        standin(1)
        rc, err, calls = post("configure", "1.0")
        check("a failing setcap: the install still succeeds, one line says what is lost",
              rc == 0 and calls and "cap_perfmon" in err and "Intel" in err, (rc, err, calls))
        empty = os.path.join(tmp, "empty")
        os.makedirs(empty)
        rc, err, calls = post("configure", "1.0", path=empty)
        check("no setcap at all: the install still succeeds, one line says so", rc == 0 and "setcap is missing" in err, (rc, err))
        os.remove(helper)
        standin(0)
        rc, err, calls = post("configure", "1.0")
        check("no helper file: setcap is not called", rc == 0 and calls == "", (rc, err, calls))

    # the user install: the same files, hotkeys and output as at BASE
    now = userinstall.collect(ROOT)
    ref = userinstall.reference()
    check("the same user-install steps as the reference", [r[0] for r in now] == [r[0] for r in ref])
    for a, b in zip(now, ref):
        check("user install %s: exit code, output, files and hotkeys as at %s" % (" ".join(a[0]), userinstall.BASE),
              a[1:] == b[1:], (a[1], a[2][-300:]) if a[1:] != b[1:] else "")
    if userinstall.have_base():
        check("the stored reference is what %s does (made again from git)" % userinstall.BASE,
              userinstall.collect_base() == ref)
    return summary("system stage")


if __name__ == "__main__":
    sys.exit(main())
