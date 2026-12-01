#!/usr/bin/env python3
import argparse
import json
import os
import pwd
import shutil
import subprocess
import sys
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent
DEFAULT_BUILD_DIR = REPO_DIR / "build"

SYSTEM_DESTS = {
    "layer_so": Path("/usr/lib/x86_64-linux-gnu/libVkLayer_gamecapture.so"),
    "layer_json": Path("/usr/share/vulkan/implicit_layer.d/gamecapture_64.json"),
    "plugin_so": Path("/usr/lib/x86_64-linux-gnu/obs-plugins/linux-gamecapture.so"),
    "locale_en": Path("/usr/share/obs/obs-plugins/linux-gamecapture/locale/en-US.ini"),
}

LEGACY_FILES = {
    "obs_vkcapture_64.json": Path("/usr/share/vulkan/implicit_layer.d/obs_vkcapture_64.json"),
    "linux-vkcapture.so": Path("/usr/lib/x86_64-linux-gnu/obs-plugins/linux-vkcapture.so"),
}

DEFAULT_DENYLIST = """# Process names (one per line) skipped by the always-on Game Capture Vulkan layer.
# Built-in defaults already skip obs, xfwm4, Xorg, Xwayland, vulkaninfo, glxinfo, etc.
"""


def _library() -> None:
    """Locate nfua_common on sys.path when present (optional for standalone use)."""
    for d in (os.environ.get("NFUA_COMMON"), str(REPO_DIR.parent / "nfua-common")):
        if d and os.path.isdir(os.path.join(d, "nfua_common")):
            if d not in sys.path:
                sys.path.insert(0, d)
            break


def _inside(path: str, top: str) -> bool:
    p, t = os.path.realpath(path), os.path.realpath(top)
    return p == t or p.startswith(t.rstrip(os.sep) + os.sep)


def in_test_harness(environ=None) -> bool:
    e = os.environ if environ is None else environ
    return bool(
        e.get("TEST_HARNESS")
        or e.get("GC_NO_REAL_SUDO")
        or e.get("PYTEST_CURRENT_TEST")
        or e.get("NFUA_HARNESS")
        or e.get("NFUA_COMMON_INSTALL_FENCE")
        or e.get("NFUA_SHELL_INSIDE_TEST")
    )


def target_path(sys_path: Path, root: Path | None) -> Path:
    if root is None:
        return sys_path
    return root / sys_path.relative_to("/")


def user_home(root: Path | None, environ=None) -> Path:
    e = os.environ if environ is None else environ
    if root is not None:
        home_override = e.get("GC_TEST_HOME")
        if home_override:
            return Path(home_override)
        return root / "home" / "user"
    return Path(e.get("HOME") or Path.home())


def refusal(environ=None, euid: int | None = None, real_home: str | None = None, root: Path | str | None = None) -> str | None:
    """Return a refusal reason if mutating --install/--undo must not run here, else None (M-110/M-126)."""
    e = os.environ if environ is None else environ
    cur_euid = os.geteuid() if euid is None else euid
    real = real_home or pwd.getpwuid(os.getuid()).pw_dir
    real_rp = os.path.realpath(real)
    real_root = root is None or os.path.realpath(str(root)) == "/"

    home_val = str(user_home(Path(str(root)) if root is not None else None, e))
    home_rp = os.path.realpath(home_val) if home_val else ""
    targets_real_home = not home_rp or _inside(home_rp, real_rp)

    if real_root and in_test_harness(e):
        return "refusing to modify real system inside a test harness: pass --root or --dry-run"

    if real_root or targets_real_home:
        _library()
        try:
            from nfua_common import automation
        except ImportError:
            automation = None

        if automation is not None:
            if cur_euid == 0:
                why = automation.session_problem(environ=e, euid=cur_euid)
                if why:
                    return why
            else:
                marked = automation.keys(e)
                if marked:
                    where = "real system" if real_root else "real home"
                    return "refusing to modify %s from %s (%s set): use --root with throwaway home or --dry-run" % (
                        where,
                        automation.label(),
                        marked[0],
                    )
        else:
            marked = sorted(k for k in e if k.startswith("CLAUDE"))
            if marked:
                return "refusing to modify real system/home from agent session (%s set)" % marked[0]
            if cur_euid == 0 and real_root:
                return "refusing root modification without nfua_common.automation check"
    return None


def run_privileged(cmd: list[str], dry_run: bool, root: Path | None) -> None:
    if root is not None:
        raise RuntimeError("Internal error: privileged command called with --root")
    if in_test_harness():
        raise RuntimeError("Refusing real sudo inside test harness")
    if dry_run:
        print("[dry-run] sudo -n " + " ".join(cmd))
        return
    prefix = [] if os.geteuid() == 0 else ["sudo", "-n"]
    subprocess.run(prefix + cmd, check=True)


def install_file(src: Path, sys_dst: Path, mode: str, dry_run: bool, root: Path | None) -> None:
    dst = target_path(sys_dst, root)
    if root is not None:
        if dry_run:
            print(f"[dry-run] install -m {mode} {src} {dst}")
            return
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        dst.chmod(int(mode, 8))
    else:
        run_privileged(["install", "-D", "-m", mode, str(src), str(dst)], dry_run, root)


def remove_file(sys_dst: Path, dry_run: bool, root: Path | None) -> None:
    dst = target_path(sys_dst, root)
    if not dst.exists() and not dst.is_symlink():
        return
    if root is not None:
        if dry_run:
            print(f"[dry-run] rm -f {dst}")
            return
        dst.unlink()
    else:
        run_privileged(["rm", "-f", str(dst)], dry_run, root)


def backup_legacy(backup_dir: Path, dry_run: bool, root: Path | None) -> None:
    for name, sys_path in LEGACY_FILES.items():
        p = target_path(sys_path, root)
        if not p.exists():
            continue
        b = backup_dir / name
        if dry_run:
            print(f"[dry-run] backup {p} -> {b} and remove {p}")
            continue
        backup_dir.mkdir(parents=True, exist_ok=True)
        if not b.exists():
            shutil.copy2(p, b)
        remove_file(sys_path, dry_run, root)


def restore_legacy(backup_dir: Path, dry_run: bool, root: Path | None) -> None:
    for name, sys_path in LEGACY_FILES.items():
        b = backup_dir / name
        if not b.exists():
            continue
        mode = "0644"
        install_file(b, sys_path, mode, dry_run, root)
        if not dry_run:
            b.unlink()


def find_built_file(build_dir: Path, name: str) -> Path:
    candidates = [build_dir / name, build_dir / "src" / name]
    for c in candidates:
        if c.exists():
            return c
    raise FileNotFoundError(f"Built file '{name}' not found in {build_dir}")


def cmd_install(build_dir: Path, dry_run: bool, root: Path | None) -> int:
    if not dry_run:
        why = refusal(root=root)
        if why:
            print(f"install.py: {why}", file=sys.stderr)
            return 3

    layer_so = find_built_file(build_dir, "libVkLayer_gamecapture.so")
    layer_json = find_built_file(build_dir, "gamecapture_64.json")
    plugin_so = find_built_file(build_dir, "linux-gamecapture.so")
    locale_en = REPO_DIR / "data" / "locale" / "en-US.ini"
    if not locale_en.exists():
        raise FileNotFoundError(f"Missing locale file: {locale_en}")

    home = user_home(root)
    backup_dir = home / ".local" / "share" / "linux-gamecapture" / "backup"
    denylist = home / ".config" / "gamecapture" / "denylist.txt"

    backup_legacy(backup_dir, dry_run, root)

    install_file(layer_so, SYSTEM_DESTS["layer_so"], "0755", dry_run, root)
    install_file(layer_json, SYSTEM_DESTS["layer_json"], "0644", dry_run, root)
    install_file(plugin_so, SYSTEM_DESTS["plugin_so"], "0755", dry_run, root)
    install_file(locale_en, SYSTEM_DESTS["locale_en"], "0644", dry_run, root)

    if not denylist.exists():
        if dry_run:
            print(f"[dry-run] create {denylist}")
        else:
            denylist.parent.mkdir(parents=True, exist_ok=True)
            denylist.write_text(DEFAULT_DENYLIST, encoding="utf-8")

    print("Installed linux-gamecapture.")
    return 0


def cmd_undo(dry_run: bool, root: Path | None) -> int:
    if not dry_run:
        why = refusal(root=root)
        if why:
            print(f"install.py: {why}", file=sys.stderr)
            return 3

    home = user_home(root)
    backup_dir = home / ".local" / "share" / "linux-gamecapture" / "backup"

    for sys_path in SYSTEM_DESTS.values():
        remove_file(sys_path, dry_run, root)

    # Clean up empty locale/plugin dirs if root mode or via sudo
    locale_dir = target_path(SYSTEM_DESTS["locale_en"].parent, root)
    plugin_dir = locale_dir.parent
    if root is not None and not dry_run:
        for d in (locale_dir, plugin_dir):
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()

    restore_legacy(backup_dir, dry_run, root)
    print("Uninstalled linux-gamecapture and restored backed-up files (if any).")
    return 0


def cmd_status(root: Path | None) -> int:
    home = user_home(root)
    backup_dir = home / ".local" / "share" / "linux-gamecapture" / "backup"
    print("Installed files:")
    for key, sys_path in SYSTEM_DESTS.items():
        p = target_path(sys_path, root)
        print(f"  {key}: {'OK' if p.exists() else 'MISSING'} ({p})")
    print("Legacy files:")
    for key, sys_path in LEGACY_FILES.items():
        p = target_path(sys_path, root)
        b = backup_dir / key
        print(f"  {key}: active={p.exists()}, backup={b.exists()}")
    denylist = home / ".config" / "gamecapture" / "denylist.txt"
    print(f"Denylist: {'OK' if denylist.exists() else 'MISSING'} ({denylist})")
    return 0


def _build_env(scratch_tmp: Path, destdir: Path | None = None) -> dict[str, str]:
    env = {}
    for k in ("PATH", "SOURCE_DATE_EPOCH", "PKG_CONFIG_PATH", "PKG_CONFIG_LIBDIR"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    env.setdefault("PATH", "/usr/bin:/bin")
    env["LANG"] = "C.UTF-8"
    env["LC_ALL"] = "C.UTF-8"
    env["HOME"] = str(scratch_tmp)
    env["TMPDIR"] = str(scratch_tmp)
    if destdir is not None:
        env["DESTDIR"] = str(destdir)
    return env


def cmd_system(destdir: Path) -> int:
    """Contract K1: out-of-tree Release build and clean staging into DESTDIR."""
    destdir = destdir.resolve()
    destdir.mkdir(parents=True, exist_ok=True)
    scratch = destdir / ".nfua-build"
    if scratch.exists():
        shutil.rmtree(scratch)
    build_dir = scratch / "build"
    tmp_dir = scratch / "tmp"
    build_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    try:
        cmake_bin = shutil.which("cmake")
        if not cmake_bin:
            raise RuntimeError("cmake is required for --system --destdir")
        gen = ["-G", "Ninja"] if shutil.which("ninja") else ["-G", "Unix Makefiles"]

        subprocess.run(
            [
                cmake_bin,
                "-S",
                str(REPO_DIR),
                "-B",
                str(build_dir),
                *gen,
                "-DCMAKE_BUILD_TYPE=Release",
                "-DCMAKE_INSTALL_PREFIX=/usr",
                "-DCMAKE_INSTALL_LIBDIR=lib/x86_64-linux-gnu",
            ],
            env=_build_env(tmp_dir),
            stdin=subprocess.DEVNULL,
            check=True,
        )
        subprocess.run(
            [cmake_bin, "--build", str(build_dir), "--parallel", str(os.cpu_count() or 2)],
            env=_build_env(tmp_dir),
            stdin=subprocess.DEVNULL,
            check=True,
        )
        subprocess.run(
            [cmake_bin, "--install", str(build_dir)],
            env=_build_env(tmp_dir, destdir=destdir),
            stdin=subprocess.DEVNULL,
            check=True,
        )

        strip_bin = shutil.which("strip")
        for key in ("layer_so", "plugin_so"):
            staged_so = target_path(SYSTEM_DESTS[key], destdir)
            if not staged_so.is_file():
                raise RuntimeError(f"Missing staged binary: {staged_so}")
            if strip_bin:
                subprocess.run(
                    [
                        strip_bin,
                        "--remove-section=.comment",
                        "--remove-section=.note",
                        "--strip-unneeded",
                        str(staged_so),
                    ],
                    env=_build_env(tmp_dir),
                    stdin=subprocess.DEVNULL,
                    check=True,
                )
            staged_so.chmod(0o755)

        for key in ("layer_json", "locale_en"):
            staged_data = target_path(SYSTEM_DESTS[key], destdir)
            if not staged_data.is_file():
                raise RuntimeError(f"Missing staged file: {staged_data}")
            staged_data.chmod(0o644)

        layer_json = target_path(SYSTEM_DESTS["layer_json"], destdir)
        layer_doc = json.loads(layer_json.read_text(encoding="utf-8"))
        lib_path = layer_doc.get("layer", {}).get("library_path")
        expected_lib = str(SYSTEM_DESTS["layer_so"])
        if lib_path != expected_lib:
            raise RuntimeError(f"Unexpected layer library_path {lib_path!r} (expected {expected_lib!r})")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)

    return 0


def _system_main(argv: list[str]) -> int:
    dest = None
    rest = []
    it = iter(argv)
    for a in it:
        if a == "--destdir":
            dest = next(it, None)
        elif a.startswith("--destdir="):
            dest = a.split("=", 1)[1]
        elif a != "--system":
            rest.append(a)
    if not dest or rest:
        print("usage: install.py --system --destdir DIR", file=sys.stderr)
        return 2
    return cmd_system(Path(dest))


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--system" in argv:
        return _system_main(argv)

    parser = argparse.ArgumentParser(description="Install or remove linux-gamecapture")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--install", action="store_true")
    group.add_argument("--undo", action="store_true")
    group.add_argument("--status", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--build-dir", type=Path, default=DEFAULT_BUILD_DIR)
    parser.add_argument("--root", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.root is not None:
        args.root = args.root.resolve()

    if args.install:
        return cmd_install(args.build_dir.resolve(), args.dry_run, args.root)
    if args.undo:
        return cmd_undo(args.dry_run, args.root)
    return cmd_status(args.root)


if __name__ == "__main__":
    sys.exit(main())
