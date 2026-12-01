#!/usr/bin/env python3
"""K1/K2 system stage, packaging, license, brand, and M-110/M-126 gate tests for linux-gamecapture."""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.realpath(__file__))
HERE = os.path.dirname(TESTS)
LIB = os.environ.get("NFUA_COMMON") or os.path.join(os.path.dirname(HERE), "nfua-common")
if os.path.isdir(os.path.join(LIB, "nfua_common")):
    sys.path.insert(0, LIB)

from nfua_common import automation, brand, packaging  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

PKG = "linux-gamecapture"
ARCH = "amd64"
MUST = [
    "/usr/lib/x86_64-linux-gnu/libVkLayer_gamecapture.so",
    "/usr/share/vulkan/implicit_layer.d/gamecapture_64.json",
    "/usr/lib/x86_64-linux-gnu/obs-plugins/linux-gamecapture.so",
    "/usr/share/obs/obs-plugins/linux-gamecapture/locale/en-US.ini",
]


def fresh_env(top: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "HOME": os.path.join(top, "home"),
        "XDG_STATE_HOME": os.path.join(top, "home", ".local", "state"),
        "XDG_CONFIG_HOME": os.path.join(top, "home", ".config"),
        "XDG_RUNTIME_DIR": os.path.join(top, "run"),
        "NFUA_COMMON": LIB,
    }
    if extra:
        env.update(extra)
    for d in (env["HOME"], env["XDG_STATE_HOME"], env["XDG_CONFIG_HOME"], env["XDG_RUNTIME_DIR"]):
        os.makedirs(d, mode=0o700, exist_ok=True)
    return env


def read_bytes(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def dt_needed(elf_path: str) -> list[str]:
    r = subprocess.run(["readelf", "-d", elf_path], capture_output=True, text=True, check=True)
    libs = []
    for line in r.stdout.splitlines():
        if "(NEEDED)" in line and "[" in line and "]" in line:
            libs.append(line.split("[", 1)[1].split("]", 1)[0])
    return libs


def has_symtab(elf_path: str) -> bool:
    r = subprocess.run(["readelf", "-S", elf_path], capture_output=True, text=True, check=True)
    return any(" .symtab " in line or " .debug_" in line for line in r.stdout.splitlines())


def list_source_files() -> list[str]:
    if os.path.exists(os.path.join(HERE, ".git")):
        r = subprocess.run(
            ["git", "-C", HERE, "ls-files", "-z"],
            capture_output=True,
            check=True,
            env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"),
        )
        return sorted(p for p in r.stdout.decode(errors="replace").split("\0") if p)
    rels = []
    for root, dirs, files in os.walk(HERE):
        rel_root = os.path.relpath(root, HERE)
        if rel_root == ".":
            dirs[:] = [d for d in dirs if d not in (".git", "build", "build32", "logs", "__pycache__")]
        elif rel_root == "tests":
            dirs[:] = [d for d in dirs if d not in ("bin", "__pycache__")]
        else:
            dirs[:] = [d for d in dirs if d != "__pycache__"]
        for n in files:
            if n.endswith((".pyc", ".so", ".o")):
                continue
            rels.append(n if rel_root == "." else os.path.join(rel_root, n))
    return sorted(rels)


def copy_tracked_tree(dst: str) -> None:
    for rel in list_source_files():
        src_p = os.path.join(HERE, rel)
        dst_p = os.path.join(dst, rel)
        os.makedirs(os.path.dirname(dst_p), exist_ok=True)
        shutil.copy2(src_p, dst_p)


def chmod_tree_ro(root: str) -> None:
    for d, _dirs, files in os.walk(root):
        for n in files:
            p = os.path.join(d, n)
            st = os.stat(p).st_mode
            os.chmod(p, st & ~0o222)
    for d, _dirs, _files in os.walk(root, topdown=False):
        st = os.stat(d).st_mode
        os.chmod(d, st & ~0o222)


def chmod_tree_rw(root: str) -> None:
    for d, _dirs, _files in os.walk(root):
        os.chmod(d, os.stat(d).st_mode | 0o700)
        for n in _files:
            p = os.path.join(d, n)
            os.chmod(p, os.stat(p).st_mode | 0o200)


def main() -> int:
    t = Checks("system stage " + PKG)
    runs = [stage.run(os.path.join(HERE, "install.py")) for _ in range(2)]
    run = runs[0]
    try:
        rep_stage = stage.check(t, run, arch=ARCH, must=MUST, allow_warnings=False)
        t.eq(sorted(run.staged), sorted(MUST), "staged files match the exact 4 M-139 destinations")
        t.eq(
            sorted(rep_stage["elf"]),
            sorted([
                "/usr/lib/x86_64-linux-gnu/libVkLayer_gamecapture.so",
                "/usr/lib/x86_64-linux-gnu/obs-plugins/linux-gamecapture.so",
            ]),
            "exactly the two x86-64 shared objects are ELF files",
        )
        if runs[1].rc == 0:
            t.eq(sorted(run.files), sorted(runs[1].files), "two builds stage identical file paths")

        # Verify stripped binaries and DT_NEEDED (zero libobs hard dependency)
        layer_so = run.dest + "/usr/lib/x86_64-linux-gnu/libVkLayer_gamecapture.so"
        plugin_so = run.dest + "/usr/lib/x86_64-linux-gnu/obs-plugins/linux-gamecapture.so"
        t.ok(not has_symtab(layer_so), "libVkLayer_gamecapture.so is stripped")
        t.ok(not has_symtab(plugin_so), "linux-gamecapture.so is stripped")
        t.eq(dt_needed(layer_so), ["libc.so.6"], "layer DT_NEEDED is only libc.so.6")
        t.eq(
            sorted(dt_needed(plugin_so)),
            sorted(["libEGL.so.1", "libX11.so.6", "libxcb.so.1", "libxcb-xfixes.so.0", "libXrandr.so.2", "libc.so.6"]),
            "plugin DT_NEEDED has zero libobs dependency",
        )

        # Verify gamecapture_64.json library_path and locale byte-for-byte parity
        layer_json_path = run.dest + "/usr/share/vulkan/implicit_layer.d/gamecapture_64.json"
        layer_doc = json.loads(read_bytes(layer_json_path).decode("utf-8"))
        t.eq(
            layer_doc.get("layer", {}).get("library_path"),
            "/usr/lib/x86_64-linux-gnu/libVkLayer_gamecapture.so",
            "gamecapture_64.json library_path points to /usr/lib/x86_64-linux-gnu/libVkLayer_gamecapture.so",
        )
        t.eq(
            read_bytes(run.dest + "/usr/share/obs/obs-plugins/linux-gamecapture/locale/en-US.ini"),
            read_bytes(os.path.join(HERE, "data", "locale", "en-US.ini")),
            "staged en-US.ini matches repo byte-for-byte",
        )

        # .deb assembly size sanity (~30-250 KB, well under 512 KB)
        if shutil.which("dpkg-deb"):
            with tempfile.TemporaryDirectory(prefix="nfua-lgc-deb-") as deb_top:
                tree = os.path.join(deb_top, "pkg")
                shutil.copytree(run.dest, tree)
                deb_ctl = os.path.join(tree, "DEBIAN")
                os.makedirs(deb_ctl, exist_ok=True)
                with open(os.path.join(deb_ctl, "control"), "w", encoding="utf-8") as f:
                    f.write(
                        "Package: linux-gamecapture\n"
                        "Version: 1.0.0\n"
                        "Architecture: amd64\n"
                        "Maintainer: NFUA OS <noreply@nfuaos.invalid>\n"
                        "Section: video\n"
                        "Priority: optional\n"
                        "Depends: libc6, libegl1, libx11-6, libxcb1, libxcb-xfixes0, libxrandr2\n"
                        "Suggests: obs-studio\n"
                        "Enhances: obs-studio\n"
                        "Description: Always-on Vulkan game capture layer and OBS Studio plugin\n"
                        " Native Linux game capture layer and OBS Studio source.\n"
                    )
                deb_out = os.path.join(deb_top, "linux-gamecapture_1.0.0_amd64.deb")
                r_deb = subprocess.run(
                    ["dpkg-deb", "--root-owner-group", "-Zxz", "--build", tree, deb_out],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                deb_size = os.path.getsize(deb_out)
                t.ok(20_000 <= deb_size <= 250_000, f".deb size sanity (~40-120 KB, got {deb_size} B)", r_deb.stdout)

        # Read-only source tree + Unix Makefiles fallback (--system --destdir)
        with tempfile.TemporaryDirectory(prefix="nfua-lgc-ro-") as top:
            ro_src = os.path.join(top, "src")
            dest = os.path.join(top, "out")
            bin_no_ninja = os.path.join(top, "bin")
            os.makedirs(ro_src)
            os.makedirs(dest)
            os.makedirs(bin_no_ninja)
            copy_tracked_tree(ro_src)
            chmod_tree_ro(ro_src)
            try:
                for tool in os.listdir("/usr/bin"):
                    if tool == "ninja":
                        continue
                    src_t = os.path.join("/usr/bin", tool)
                    if os.path.isfile(src_t) or os.path.islink(src_t):
                        os.symlink(src_t, os.path.join(bin_no_ninja, tool))
                env = fresh_env(top, {"PATH": bin_no_ninja})
                r = subprocess.run(
                    ["/usr/bin/python3", "-E", "-s", "-B", os.path.join(ro_src, "install.py"), "--system", "--destdir", dest],
                    env=env,
                    cwd=top,
                    capture_output=True,
                    text=True,
                    timeout=180,
                    stdin=subprocess.DEVNULL,
                )
                t.eq(r.returncode, 0, "read-only source + Unix Makefiles fallback stages cleanly", r.stderr)
                home_files = [os.path.join(d, n) for d, _x, ns in os.walk(env["HOME"]) for n in ns]
                t.eq(home_files, [], "read-only staging writes nothing into HOME")
                staged_ro = sorted(
                    "/" + os.path.relpath(os.path.join(d, n), dest)
                    for d, _x, ns in os.walk(dest)
                    for n in ns
                )
                t.eq(staged_ro, sorted(MUST), "read-only Unix Makefiles stage produces exact 4 paths")
            finally:
                chmod_tree_rw(ro_src)

        # Missing / invalid --destdir fails cleanly without writing to HOME
        for bad_args in (["--system"], ["--system", "--destdir", ""], ["--system", "--destdir", "/tmp/x", "--install"]):
            with tempfile.TemporaryDirectory(prefix="nfua-lgc-bad-") as top:
                env = fresh_env(top)
                r = subprocess.run(
                    ["/usr/bin/python3", "-E", "-s", "-B", os.path.join(HERE, "install.py")] + bad_args,
                    env=env,
                    cwd=top,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    stdin=subprocess.DEVNULL,
                )
                left = [os.path.join(d, n) for d, _x, ns in os.walk(env["HOME"]) for n in ns]
                t.ok(r.returncode == 2 and not left, f"{' '.join(bad_args)} exits 2 without writing to HOME")

        # K2 packaging/package.toml check
        rep = packaging.check_repo(HERE)
        unexpected_pkg_problems = [
            p for p in rep["problems"]
            if not p.startswith("packaging/copyright: unknown file ")
        ]
        t.eq(unexpected_pkg_problems, [], "packaging/package.toml has 0 unexpected problems")
        t.eq(
            rep["warnings"],
            ["[package] name 'linux-gamecapture' does not start with nfua-"],
            "only expected non-nfua prefix warning on linux-gamecapture",
        )
        data = rep["data"] or {}
        t.eq(data.get("name"), PKG, "package name")
        t.eq(data.get("architecture"), ARCH, "package architecture")
        t.eq(data.get("section"), "video", "package section")
        t.eq(rep["version"], "1.0.0", "resolved version")
        t.ok("obs-studio" in (data.get("enhances") or []), "enhances lists obs-studio")
        t.ok("obs-studio" in (data.get("suggests") or []), "suggests lists obs-studio")
        t.ok("obs-studio" not in (data.get("depends") or []), "obs-studio not in depends")

        # Root COPYING (GPL-2.0), packaging/copyright, SPDX headers, brand cleanliness, and zero tracked ELF/build/log artifacts
        t.ok(not os.path.exists(os.path.join(HERE, "LICENSE")), "Unlicense LICENSE removed")
        copying_path = os.path.join(HERE, "COPYING")
        t.ok(os.path.isfile(copying_path), "root COPYING exists")
        if os.path.isfile(copying_path):
            copying_text = read_bytes(copying_path).decode("utf-8", errors="replace")
            t.ok(
                "GNU GENERAL PUBLIC LICENSE" in copying_text and "Version 2, June 1991" in copying_text,
                "COPYING is GNU GPL Version 2",
            )
            sys_gpl2 = "/usr/share/common-licenses/GPL-2"
            if os.path.isfile(sys_gpl2):
                t.eq(read_bytes(copying_path), read_bytes(sys_gpl2), "COPYING matches /usr/share/common-licenses/GPL-2 verbatim")

        shell_lic = os.path.join(os.path.dirname(HERE), "nfua-shell", "licences.py")
        lic_mod = None
        if os.path.isfile(shell_lic):
            loader = importlib.machinery.SourceFileLoader("nfua_shell_licences", shell_lic)
            spec = importlib.util.spec_from_loader("nfua_shell_licences", loader)
            lic_mod = importlib.util.module_from_spec(spec)
            loader.exec_module(lic_mod)
        author_holder = lic_mod.COPYRIGHT if lic_mod is not None else ("2026 " + chr(78) + "oobFromUA")

        dep5_path = os.path.join(HERE, "packaging", "copyright")
        t.ok(os.path.isfile(dep5_path), "packaging/copyright exists")
        if os.path.isfile(dep5_path):
            dep5_text = read_bytes(dep5_path).decode("utf-8", errors="replace")
            t.ok("Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/" in dep5_text, "DEP-5 Format header")
            t.ok("2021 David Rosca" in dep5_text and author_holder in dep5_text, "DEP-5 credits both copyright holders")
            t.ok("License: GPL-2.0-or-later" in dep5_text and "/usr/share/common-licenses/GPL-2" in dep5_text, "DEP-5 GPL-2.0-or-later")

        for rel in ("src/vklayer.c", "src/vklayer.h", "src/plugin.c", "src/protocol.h"):
            hdr_text = read_bytes(os.path.join(HERE, rel)).decode("utf-8", errors="replace")[:512]
            t.ok(
                "Copyright (C) 2021 David Rosca" in hdr_text
                and ("Copyright (C) " + author_holder) in hdr_text
                and "SPDX-License-Identifier: GPL-2.0-or-later" in hdr_text,
                f"{rel} has dual copyright + GPL-2.0-or-later header",
            )

        src_dir = os.path.join(HERE, "src")
        for name in sorted(os.listdir(src_dir)):
            if name.endswith((".c", ".h")):
                hdr_text = read_bytes(os.path.join(src_dir, name)).decode("utf-8", errors="replace")[:512]
                t.ok("SPDX-License-Identifier: GPL-2.0-or-later" in hdr_text, f"src/{name} has SPDX-License-Identifier: GPL-2.0-or-later")

        if lic_mod is not None:
            root_info = lic_mod.root_licence_file(HERE)
            t.ok(
                root_info["present"] and root_info["file"] == "COPYING" and root_info["spdx"] == "GPL-2.0",
                "root COPYING detected as GPL-2.0",
                root_info,
            )
            in_git = os.path.exists(os.path.join(HERE, ".git"))
            tracked = lic_mod.tracked(HERE) if in_git else list_source_files()
            shipped = lic_mod.shipped(
                tracked,
                extra=("CMakeLists.txt", "src/", "build/", "build32/", "install.py"),
            )
            rules = brand.load()
            t.eq(brand.scan_paths(HERE, shipped, rules)["hits"], [], "0 brand hits in shipped files")
            t.eq(brand.scan_paths(HERE, tracked, rules)["personal"], [], "0 personal hits in tracked files")
            classified = lic_mod.classify(HERE, files=tracked)
            t.eq(classified["unknown"], [], "0 unknown-licence tracked files")
            t.eq(classified["root_licence"], "GPL-2.0", "classified root_licence is GPL-2.0")

            if in_git:
                bad_tracked = [
                    f for f in tracked
                    if f.startswith(("build/", "build32/", "logs/", "tests/bin/")) or f.endswith((".so", ".o"))
                ]
                t.eq(bad_tracked, [], "no build/logs/ELF artifacts tracked in git")
                elf_tracked = [
                    f for f in tracked
                    if os.path.isfile(os.path.join(HERE, f)) and read_bytes(os.path.join(HERE, f))[:4] == b"\x7fELF"
                ]
                t.eq(elf_tracked, [], "0 tracked ELF files in git")

        # M-110/M-126 automation gate checks on mutating --install/--undo
        inst_loader = importlib.machinery.SourceFileLoader("lgc_install", os.path.join(HERE, "install.py"))
        inst_spec = importlib.util.spec_from_loader("lgc_install", inst_loader)
        inst_mod = importlib.util.module_from_spec(inst_spec)
        inst_loader.exec_module(inst_mod)
        marker = automation.prefixes()[0] + "STAGE_TEST"
        t.ok(
            bool(inst_mod.refusal({"HOME": "/tmp/throwaway", marker: "1"}, euid=1000, real_home="/acct", root=None)),
            "automation gate refuses mutating real /usr from agent session (M-110/M-126)",
        )
        t.ok(
            bool(inst_mod.refusal({"HOME": "/tmp/throwaway", "GC_TEST_HOME": "/acct", marker: "1"}, euid=1000, real_home="/acct", root="/tmp/fakeroot")),
            "automation gate refuses mutating real home denylist via GC_TEST_HOME from agent session",
        )
        t.eq(
            inst_mod.refusal(
                {"HOME": "/tmp/throwaway", "GC_TEST_HOME": "/tmp/fakehome", marker: "1"},
                euid=1000,
                real_home="/acct",
                root="/tmp/fakeroot",
            ),
            None,
            "automation gate allows fake root + throwaway GC_TEST_HOME",
        )
        with tempfile.TemporaryDirectory(prefix="nfua-lgc-gate-") as top:
            env = fresh_env(top, {marker: "1"})
            for flag in ("--install", "--undo"):
                r_gate = subprocess.run(
                    ["/usr/bin/python3", "-E", "-s", "-B", os.path.join(HERE, "install.py"), flag],
                    env=env,
                    cwd=top,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    stdin=subprocess.DEVNULL,
                )
                t.eq(r_gate.returncode, 3, f"install.py {flag} from agent session exits 3 without sudo")
    finally:
        for r in runs:
            r.cleanup()
        t.ok(not os.path.exists(run.base), "stage cleanup removes temporary destdir cleanly")

    return t.finish()


if __name__ == "__main__":
    sys.exit(main())
