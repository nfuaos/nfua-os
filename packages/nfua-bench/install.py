#!/usr/bin/env python3
"""Install NFUA Performance Index (`nfua-bench`): user launcher, .desktop entry, multi-size RGBA PNG icons,
and compiled native core `nfua-bench-core`. Supports `--status`, `--undo`, and `--system --destdir DIR` (contract K1)."""
import os
import shutil
import subprocess
import sys

GIVEN_LIB = os.environ.get("NFUA_COMMON")
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_bench import wire  # noqa: E402,F401
from nfua_bench import APP, CFG_APP, DISPLAY_NAME  # noqa: E402
from nfua_common import installer, paths  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
ICON_DIR = os.path.join(HERE, "assets", "icons")
CORE_SRC = os.path.join("native", "bench_core.c")


def ins():
    return installer.Installer(APP, here=HERE, state_file=os.path.join(paths.config_dir(CFG_APP), "install-state.json"))


def argv():
    head = ["env", "NFUA_COMMON=" + GIVEN_LIB] if GIVEN_LIB else []
    return head + ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def icon_paths():
    """Return [(size, path)] for the bundled multi-size transparent RGBA PNG icons."""
    out = []
    for z in SIZES:
        p = os.path.join(ICON_DIR, "%s-%d.png" % (APP, z))
        if not os.path.isfile(p):
            raise FileNotFoundError("Missing bundled icon asset: %s" % p)
        out.append((z, p))
    return out


def menu_keys(command):
    return dict(
        Name=DISPLAY_NAME,
        GenericName="System Benchmark",
        Comment="Measure CPU, memory, 3D graphics, storage IOPS, and media performance",
        Exec=command,
        Icon=APP,
        Terminal=False,
        StartupWMClass=APP,
        Categories=["System", "Utility", "Qt"],
        Keywords=["benchmark", "performance", "index", "cpu", "memory", "gpu", "storage", "iops", "score"],
    )


def _compile_local_core():
    cc = shutil.which("gcc") or shutil.which("cc")
    if not cc:
        return
    out_dir = os.path.join(HERE, "build")
    os.makedirs(out_dir, exist_ok=True)
    out_bin = os.path.join(out_dir, "nfua-bench-core")
    subprocess.run([cc, "-O2", "-pthread", "-Wall", os.path.join(HERE, CORE_SRC),
                    "-o", out_bin, "-lm", "-lpthread"], check=True)


def install():
    _compile_local_core()
    i = ins()
    i.launcher(APP, argv())
    for z, path in icon_paths():
        i.icon_file(APP, z, path)
    i.desktop_entry(APP, **menu_keys(i.bin(APP)))
    i.finish()
    return True


def undo():
    return ins().undo()


def status():
    rows = ins().status()
    for path, st in rows:
        print("%-10s %s" % (st, path))
    if not rows:
        print("not installed")
    return 0 if rows and all(st == "installed" for _p, st in rows) else 1


SYSTEM_SKIP = ("shots", "tests", "packaging", "native", "build")
SYSTEM_SKIP_FILES = ("install.py", ".git")


def system(st):
    """Contract K1 staged layout under st.destdir."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.cc(st.app_dir() + "/nfua-bench-core", [CORE_SRC], cflags=("-O2", "-pthread", "-Wall"), libs=("-lm", "-lpthread"))
    st.launcher(APP, script="run.py")
    for z, path in icon_paths():
        st.icon_file(APP, z, path)
    st.desktop_entry(APP, **menu_keys(APP))
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
