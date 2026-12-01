#!/usr/bin/env python3
"""The package's staged install (M-148, contract K1/K2): `install.py --system --destdir DIR` into a
fresh folder with a fresh HOME (nfua_common.testing.stage).

Checks: exit 0, nothing in HOME, real /usr /etc / home install folders unchanged, layout lint
(0 problems, 0 warnings), byte-for-byte parity of staged program and LICENSE, wrapper correctness,
no repo-only / examples / build scratch shipped, clean removal on empty destdir, staged CLI execution
from its own folder, packaging/package.toml (K2) with 0 problems/warnings and 0 ELF files, root
LICENSE + licences cleanliness, and M-110/M-126 automation gate checks.
Prints PASS / FAIL lines and "N passed, M failed".
"""
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.realpath(__file__))
HERE = os.path.dirname(TESTS)
LIB = os.environ.get("NFUA_COMMON") or os.path.join(os.path.dirname(HERE), "nfua-common")
if os.path.isdir(os.path.join(LIB, "nfua_common")):
    sys.path.insert(0, LIB)

from nfua_common import automation, packaging  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

PKG = "nfua-window-memory"
APP_DIR = "/usr/lib/nfua/" + PKG
ARCH = "all"
MUST = [
    "/usr/bin/" + PKG,
    APP_DIR + "/" + PKG,
    APP_DIR + "/LICENSE",
]
NOT_SHIPPED = (
    APP_DIR + "/examples/",
    APP_DIR + "/tests/",
    APP_DIR + "/packaging/",
    APP_DIR + "/README.md",
    APP_DIR + "/install.py",
    APP_DIR + "/window-memory",
    APP_DIR + "/.git",
    APP_DIR + "/__pycache__",
)


def fresh_env(top):
    env = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "HOME": os.path.join(top, "home"),
        "XDG_STATE_HOME": os.path.join(top, "home", ".local", "state"),
        "XDG_CONFIG_HOME": os.path.join(top, "home", ".config"),
        "XDG_RUNTIME_DIR": os.path.join(top, "run"),
        "NFUA_COMMON": LIB,
    }
    for d in (env["HOME"], env["XDG_STATE_HOME"], env["XDG_CONFIG_HOME"], env["XDG_RUNTIME_DIR"]):
        os.makedirs(d, mode=0o700, exist_ok=True)
    return env


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def main():
    t = Checks("system stage " + PKG)
    runs = [stage.run(os.path.join(HERE, "install.py")) for _ in range(2)]
    run = runs[0]
    try:
        rep_stage = stage.check(t, run, arch=ARCH, must=MUST, allow_warnings=False)
        staged = set(run.staged)
        t.eq(sorted(staged), sorted(MUST), "staged files match the exact package manifest")
        t.eq(
            sorted(p for p in staged if p.startswith(NOT_SHIPPED)),
            [],
            "not shipped: examples, tests, docs, installer, compat link, packaging, git",
        )
        t.eq(rep_stage["elf"], [], "no ELF binaries staged (arch all)")

        if runs[1].rc == 0:
            t.eq(sorted(run.files), sorted(runs[1].files), "two builds stage the same files")

        # Byte-for-byte parity and executable permissions
        staged_prog = run.dest + APP_DIR + "/" + PKG
        staged_lic = run.dest + APP_DIR + "/LICENSE"
        wrapper = run.dest + "/usr/bin/" + PKG
        t.ok(
            os.path.isfile(staged_prog) and read_bytes(staged_prog) == read_bytes(os.path.join(HERE, PKG)),
            "staged program matches repo file byte for byte",
        )
        t.ok(os.access(staged_prog, os.X_OK), "staged program is executable")
        t.ok(
            os.path.isfile(staged_lic) and read_bytes(staged_lic) == read_bytes(os.path.join(HERE, "LICENSE")),
            "staged LICENSE matches repo LICENSE byte for byte",
        )
        t.eq(
            read_bytes(wrapper).decode("utf-8"),
            '#!/bin/sh\nexec /usr/bin/python3 %s/%s "$@"\n' % (APP_DIR, PKG),
            "wrapper executes packaged program with /usr/bin/python3",
        )
        t.ok(os.access(wrapper, os.X_OK), "wrapper is executable")

        # Staged program executes cleanly from its own staged directory (no display, fresh HOME)
        with tempfile.TemporaryDirectory(prefix="nfua-stage-wm-") as top:
            env = fresh_env(top)
            r = subprocess.run(
                ["/usr/bin/python3", "-B", staged_prog, "--migrate"],
                env=env,
                cwd=top,
                capture_output=True,
                text=True,
                timeout=30,
                stdin=subprocess.DEVNULL,
            )
            t.eq((r.returncode, r.stdout.strip()), (0, "none"), "staged program --migrate works in fresh HOME", r.stderr)
            spots_dir = os.path.join(env["XDG_STATE_HOME"], "nfua", "window-memory", "spots")
            os.makedirs(spots_dir, exist_ok=True)
            with open(os.path.join(spots_dir, "demo"), "w", encoding="utf-8") as f:
                f.write("100 200 800 600 2 30\n")
            r2 = subprocess.run(
                ["/usr/bin/python3", "-B", staged_prog, "mpv-geometry", "demo"],
                env=env,
                cwd=top,
                capture_output=True,
                text=True,
                timeout=30,
                stdin=subprocess.DEVNULL,
            )
            t.eq((r2.returncode, r2.stdout.strip()), (0, "800x600+100+200"), "staged program mpv-geometry works", r2.stderr)

        # Missing / empty --destdir must fail cleanly without touching HOME
        for bad_args in (["--system"], ["--system", "--destdir", ""]):
            with tempfile.TemporaryDirectory(prefix="nfua-stage-bad-") as top:
                env = fresh_env(top)
                r = subprocess.run(
                    ["/usr/bin/python3", "-I", "-B", os.path.join(HERE, "install.py")] + bad_args,
                    env=env,
                    cwd=top,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    stdin=subprocess.DEVNULL,
                )
                left = [os.path.join(d, n) for d, _x, ns in os.walk(env["HOME"]) for n in ns]
                t.ok(r.returncode != 0 and not left, "%s fails cleanly and writes nothing to HOME" % " ".join(bad_args))

        # Clean staging into an empty destdir and clean removal
        with tempfile.TemporaryDirectory(prefix="nfua-stage-empty-") as top:
            dest = os.path.join(top, "destdir")
            os.makedirs(dest)
            env = fresh_env(top)
            r = subprocess.run(
                ["/usr/bin/python3", "-I", "-B", os.path.join(HERE, "install.py"), "--system", "--destdir", dest],
                env=env,
                cwd=top,
                capture_output=True,
                text=True,
                timeout=30,
                stdin=subprocess.DEVNULL,
            )
            t.eq(r.returncode, 0, "staging into an empty existing destdir succeeds", r.stderr)
            shutil.rmtree(dest)
            t.ok(not os.path.exists(dest) and sorted(os.listdir(top)) == ["home", "run"], "empty destdir removes cleanly")

        # K2 packaging/package.toml check
        rep = packaging.check_repo(HERE)
        t.eq(rep["problems"], [], "packaging/package.toml has 0 problems")
        t.eq(rep["warnings"], [], "packaging/package.toml has 0 warnings")
        data = rep["data"] or {}
        t.eq(data.get("name"), PKG, "package name")
        t.eq(data.get("architecture"), ARCH, "package architecture")
        t.eq(rep["version"], "0", "resolved version")
        t.eq(data.get("hotkey", []), [], "no [[hotkey]] entries")

        # Root Unlicense and licences cleanliness
        lic_file = os.path.join(HERE, "LICENSE")
        t.ok(os.path.isfile(lic_file), "root LICENSE exists")
        shell_lic = os.path.join(os.path.dirname(HERE), "nfua-shell", "licences.py")
        if os.path.isfile(shell_lic):
            loader = importlib.machinery.SourceFileLoader("nfua_shell_licences", shell_lic)
            spec = importlib.util.spec_from_loader("nfua_shell_licences", loader)
            lic_mod = importlib.util.module_from_spec(spec)
            loader.exec_module(lic_mod)
            root_info = lic_mod.root_licence_file(HERE)
            t.ok(root_info["present"] and root_info["unlicense"], "root LICENSE is Unlicense", root_info)
            rel_probs = lic_mod.release_problems(lic_mod.classify(HERE))
            t.eq(rel_probs, [], "licences.release_problems is empty (no unknown files/binaries)")

        # M-110/M-126 automation gate checks (fake real_home, never touches real ~)
        inst_loader = importlib.machinery.SourceFileLoader("wm_install", os.path.join(HERE, "install.py"))
        inst_spec = importlib.util.spec_from_loader("wm_install", inst_loader)
        inst_mod = importlib.util.module_from_spec(inst_spec)
        inst_loader.exec_module(inst_mod)
        marker = automation.prefixes()[0] + "STAGE_TEST"
        t.ok(
            bool(inst_mod.refusal({"HOME": "/tmp/throwaway", "XDG_STATE_HOME": "/acct/.local/state", marker: "1"},
                                  euid=1000, real_home="/acct")),
            "automation gate refuses XDG_STATE_HOME inside real home (M-110/M-126)",
        )
        t.eq(
            inst_mod.refusal({"HOME": "/tmp/throwaway", marker: "1"}, euid=1000, real_home="/acct"),
            None,
            "automation gate allows throwaway HOME",
        )
    finally:
        for r in runs:
            r.cleanup()
        t.ok(not os.path.exists(run.base), "stage cleanup removes temporary destdir cleanly")

    return t.finish()


if __name__ == "__main__":
    sys.exit(main())
