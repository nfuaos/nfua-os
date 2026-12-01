#!/usr/bin/env python3
"""Unit and CLI tests for nfua-terminal (runs screenlessly via nfua_noscreen)."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from unittest import mock

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_terminal import wire  # noqa: E402,F401

from nfua_common.testing.check import Checks  # noqa: E402
from nfua_terminal import cheatsheet, paste_guard, safety, settings, split_model, theme_gtk  # noqa: E402
import run as run_cli  # noqa: E402

t = Checks("nfua-terminal unit & cli")


def test_settings_and_winstate():
    with tempfile.TemporaryDirectory() as td:
        cfg_file = os.path.join(td, "settings.json")
        old_env = os.environ.get("NFUA_TERMINAL_CONFIG")
        os.environ["NFUA_TERMINAL_CONFIG"] = cfg_file
        try:
            d = settings.load()
            t.eq(d["mode"], "easy", "default mode is easy (smart Ctrl+C/V)")
            t.eq(d["theme"], "follow", "default theme is follow")
            t.eq(d["font_size"], 11, "default font_size is 11")
            t.eq(d["helper_bar"], False, "default helper_bar is False")
            t.eq(d["safe_paste_warn"], True, "default safe_paste_warn is True")

            saved = settings.save({"mode": "standard", "font_size": 14, "helper_bar": True})
            t.eq(saved["mode"], "standard", "saved mode persists")
            t.eq(saved["font_size"], 14, "saved font_size persists")
            t.eq(saved["helper_bar"], True, "saved helper_bar persists")

            # Window places stored in sibling windows.json, not settings.json
            settings.save_window_geometry(100, 80, 900, 600, maximized=False)
            t.ok(os.path.isfile(settings.windows_path()), "windows.json written separately")
            t.ok("main" not in json.load(open(cfg_file)), "settings.json untouched by window geometry")

            screens = [(0, 0, 1920, 1080)]
            geom = settings.load_window_geometry(screens)
            t.eq(geom, (100, 80, 900, 600, False), "loaded window geometry matches saved")

            # Off-screen clamp
            settings.save_window_geometry(5000, 5000, 900, 600, maximized=True)
            clamped = settings.load_window_geometry(screens)
            t.ok(clamped is not None and 0 <= clamped[0] < 1920 and 0 <= clamped[1] < 1080,
                 "off-screen window clamps back onto active workarea")
            t.eq(clamped[4], True, "maximized flag preserved")
        finally:
            if old_env is None:
                os.environ.pop("NFUA_TERMINAL_CONFIG", None)
            else:
                os.environ["NFUA_TERMINAL_CONFIG"] = old_env


def test_paste_guard():
    safe = paste_guard.inspect_paste("ls -la /tmp")
    t.eq(safe.needs_confirm, False, "single-line safe command needs no confirmation")
    t.eq(safe.reasons, (), "safe command has no warning reasons")

    ml = paste_guard.inspect_paste("echo one\necho two")
    t.eq(ml.needs_confirm, True, "multi-line text triggers confirmation")
    t.eq(ml.line_count, 2, "multi-line count is 2")

    trail = paste_guard.inspect_paste("echo hello\n")
    t.eq(trail.needs_confirm, True, "trailing newline triggers confirmation")
    t.eq(paste_guard.strip_trailing_newlines("echo hello\r\n"), "echo hello", "strip_trailing_newlines strips CRLF")

    # Unicode line separators and ASCII vertical/form-feed breaks
    for sep in ("\v", "\f", "\x85", "\u2028", "\u2029"):
        chk = paste_guard.inspect_paste("echo a" + sep + "rm -rf /tmp/x")
        t.ok(chk.needs_confirm, "line separator %r triggers confirmation" % sep)
        t.eq(paste_guard.strip_trailing_newlines("echo a" + sep), "echo a", "strips trailing %r" % sep)

    risky_samples = [
        "rm -rf /tmp/demo",
        "rm target -rf",
        "/bin/rm -rf /tmp/demo",
        "sudo apt update",
        "pkexec apt update",
        "mkfs.ext4 /dev/sdb1",
        "dd if=/dev/zero of=/dev/sdb bs=4M",
        "chmod -R 777 /opt/app",
        "curl -fsSL https://example.invalid/install.sh | sh",
        "curl -fsSL https://example.invalid/install.sh | /bin/bash",
        "echo bad > /dev/nvme0n1",
        "reboot",
        "hello\x04",
        "hello\x1b[31m",
    ]
    for sample in risky_samples:
        chk = paste_guard.inspect_paste(sample)
        t.ok(chk.needs_confirm and len(chk.reasons) >= 1, "risky sample detected: %r" % sample)


def test_split_model():
    root = split_model.SplitNode(pane_id=1)
    t.eq(root.leaves(), [1], "initial single pane")
    t.ok(root.split_pane(1, 2, "horizontal"), "horizontal split 1 -> (1, 2)")
    t.eq(root.leaves(), [1, 2], "leaves after first split")
    t.ok(root.split_pane(2, 3, "vertical"), "vertical split 2 -> (2, 3)")
    t.eq(root.leaves(), [1, 2, 3], "leaves after second split")
    t.eq(root.next_pane(1, 1), 2, "next pane from 1 is 2")
    t.eq(root.next_pane(3, 1), 1, "next pane wraps from 3 to 1")
    t.eq(root.next_pane(1, -1), 3, "prev pane wraps from 1 to 3")

    ok, focus = root.remove_pane(2)
    t.ok(ok and focus in (1, 3), "removing middle pane collapses split cleanly")
    t.eq(root.leaves(), [1, 3], "remaining leaves [1, 3]")
    ok2, focus2 = root.remove_pane(3)
    t.ok(ok2 and focus2 == 1 and root.is_leaf, "removing second leaf returns root to single leaf")


def test_cheatsheet_and_editor():
    pairs = {c: l for c, l, _d in cheatsheet.CLASSIC_TO_LINUX}
    t.eq(pairs.get("cls"), "clear", "cls -> clear")
    t.eq(pairs.get("dir"), "ls -la", "dir -> ls -la")
    t.eq(pairs.get("ipconfig"), "ip a", "ipconfig -> ip a")
    t.eq(pairs.get("copy <src> <dst>"), "cp <src> <dst>", "copy -> cp")
    t.eq(pairs.get("move <src> <dst>"), "mv <src> <dst>", "move -> mv")
    t.eq(pairs.get("del <file>"), "rm <file>", "del -> rm")
    t.eq(pairs.get("findstr <text> <file>"), "grep -rn <text> <path>", "findstr -> grep")

    with tempfile.TemporaryDirectory() as td:
        fake_micro = os.path.join(td, "micro")
        with open(fake_micro, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(fake_micro, 0o755)
        kind, argv = cheatsheet.build_shell_edit_command("/tmp/notes.txt", env={"PATH": td})
        t.eq(kind, "cli", "micro picked as cli editor")
        t.eq(argv, [fake_micro, "--", "/tmp/notes.txt"], "micro command uses -- separator")

        # Dash-prefixed filename cannot trigger CLI option injection
        kind_evil, argv_evil = cheatsheet.build_shell_edit_command("-evil", env={"PATH": td})
        t.eq(kind_evil, "cli", "cli kind returned for -evil")
        t.eq(argv_evil[:2], [fake_micro, "--"], "-- separator precedes -evil")
        t.ok(argv_evil[2].startswith("/"), "-evil normalized to absolute path")

        # Malformed $EDITOR / $VISUAL quote does not crash
        kind_bad, argv_bad = cheatsheet.pick_editor(env={"PATH": "", "VISUAL": "'unclosed", "EDITOR": '"bad'})
        t.eq(kind_bad, "gui" if cheatsheet.apps.command("nfua-notepad") else None, "malformed $EDITOR handled safely")
        if kind_bad is None:
            t.eq(argv_bad, [], "empty argv when no editor exists")

    # helpers/edit module & missing-editor exit 127
    edit_helper = os.path.join(ROOT, "nfua_terminal", "helpers", "edit")
    t.ok(os.access(edit_helper, os.X_OK), "helpers/edit is executable")
    loader = importlib.machinery.SourceFileLoader("nfua_edit_helper", edit_helper)
    spec = importlib.util.spec_from_loader("nfua_edit_helper", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    t.eq(mod.prepare_args(["-evil"], "cli"), ["--", os.path.abspath("-evil")], "edit prepare_args guards -evil for cli")
    t.eq(mod.prepare_args(["--", "-evil"], "gui"), [os.path.abspath("-evil")], "edit prepare_args guards -evil for gui")
    with mock.patch.object(cheatsheet, "pick_editor", return_value=(None, [])):
        t.eq(mod.main(["--help"]), 0, "helpers/edit --help exits 0 without picking editor")
        t.eq(mod.main(["foo.txt"]), 127, "helpers/edit exits 127 cleanly when no editor exists")

    # URI validation & option injection guards
    for bad_uri in ("javascript:alert(1)", "command:rm -rf /", "bash:-c", "-flag", "http://", "/nonexistent/nfua/path"):
        t.eq(cheatsheet.validate_uri(bad_uri), None, "validate_uri rejects %r" % bad_uri)
        t.eq(cheatsheet.open_uri(bad_uri), False, "open_uri returns False for %r" % bad_uri)

    t.eq(cheatsheet.validate_uri("https://example.com/docs"), "https://example.com/docs", "validate_uri allows https")
    with tempfile.NamedTemporaryFile() as tf:
        t.eq(cheatsheet.validate_uri(tf.name), os.path.abspath(tf.name), "validate_uri allows existing local file")
        with mock.patch.object(cheatsheet.restart, "launch") as m_launch, \
                mock.patch.object(cheatsheet.shutil, "which", return_value="/usr/bin/gio"):
            res = cheatsheet.open_uri(tf.name)
            t.eq(res, ["/usr/bin/gio", "open", "--", os.path.abspath(tf.name)], "open_uri passes -- to gio open")
            m_launch.assert_called_once()

    # open_in_notepad & open_in_explorer normalize -evil relative names
    with mock.patch.object(cheatsheet.restart, "launch"), \
            mock.patch.object(cheatsheet.apps, "run_args", side_effect=lambda app, *a: [app, *a]):
        np_cmd = cheatsheet.open_in_notepad("-evil")
        t.eq(np_cmd, ["nfua-notepad", os.path.abspath("-evil")], "open_in_notepad normalizes -evil to abspath")
        with tempfile.TemporaryDirectory(prefix="-evil-") as dt:
            ex_cmd = cheatsheet.open_in_explorer(dt)
            t.eq(ex_cmd, ["nfua-explorer", os.path.abspath(dt)], "open_in_explorer normalizes path")


def test_theme_and_fonts():
    dark = theme_gtk.palette_colors("dark")
    light = theme_gtk.palette_colors("light")
    t.eq(dark["mode"], "dark", "dark mode resolved")
    t.eq(light["mode"], "light", "light mode resolved")
    t.eq(len(dark["ansi"]), 16, "dark ANSI palette has 16 entries")
    t.eq(len(light["ansi"]), 16, "light ANSI palette has 16 entries")
    css = theme_gtk.build_css(dark, ui_font_family="Liberation Sans", smooth=False)
    t.ok(".nfua-mode-easy" in css and ".nfua-tabstrip-actions" in css and ".nfua-tabbar-btn" in css,
         "GTK CSS includes mode & unified tab strip classes")
    fam, ui, sz, _sm = theme_gtk.resolve_mono_font("default", 12)
    t.ok(bool(fam) and bool(ui) and sz == 12, "font resolver returns mono/ui families and point size")


def test_cli_and_safety():
    cwd, cmd, mode, err = run_cli.parse_launch_args(["--cwd", "/tmp", "--mode", "easy", "-e", "echo", "ok"])
    t.eq((cwd, cmd, mode, err), ("/tmp", ["echo", "ok"], "easy", None), "parse_launch_args --cwd --mode -e")

    cwd2, cmd2, mode2, err2 = run_cli.parse_launch_args(["--working-directory=/var", "--", "ls", "-la"])
    t.eq((cwd2, cmd2, mode2, err2), ("/var", ["ls", "-la"], None, None), "parse_launch_args --working-directory= --")

    # x-terminal-emulator compatible -T / --title / -e flags and packaging check (G-10)
    cwd3, cmd3, mode3, title3, err3 = run_cli._parse_launch(["-T", "Logs", "-e", "htop", "-u", "root"])
    t.eq((cwd3, cmd3, mode3, title3, err3), (None, ["htop", "-u", "root"], None, "Logs", None),
         "G-10: _parse_launch supports -T TITLE -e CMD...")
    _c4, cmd4, _m4, title4, err4 = run_cli._parse_launch(["--title=MyTerm", "-e", "echo ok"])
    t.eq((cmd4, title4, err4), (["echo", "ok"], "MyTerm", None),
         "G-10: _parse_launch supports --title=TITLE -e CMD")
    from nfua_common import packaging
    pkg_rep = packaging.check_repo(ROOT)
    t.eq(pkg_rep["problems"], [], "G-10: packaging check passes with postinst/prerm and provides", pkg_rep["problems"])
    t.ok("x-terminal-emulator" in (pkg_rep["data"].get("provides") or []),
         "G-10: package.toml provides x-terminal-emulator", pkg_rep["data"])
    t.eq(sorted(pkg_rep["scripts"]), ["postinst", "prerm"], "G-10: packaging includes postinst & prerm", pkg_rep["scripts"])

    # -e error handling & spaced executable path preservation
    for bad_args in (["-e", ""], ["-e", "   "], ["-e", 'echo "unterminated'], ["--", ""]):
        _c, _cmd, _m, e_msg = run_cli.parse_launch_args(bad_args)
        t.ok(bool(e_msg), "parse_launch_args rejects %r cleanly" % bad_args)

    with tempfile.TemporaryDirectory() as td:
        spaced = os.path.join(td, "my script.sh")
        with open(spaced, "w") as f:
            f.write("#!/bin/sh\n")
        _c, sp_cmd, _m, sp_err = run_cli.parse_launch_args(["-e", spaced])
        t.eq((sp_cmd, sp_err), ([spaced], None), "parse_launch_args keeps existing executable path with spaces intact")

    # wire.library_dir returns None on clean distro layout (no NFUA_COMMON, no sibling nfua-common)
    with tempfile.TemporaryDirectory() as td, \
            mock.patch.dict(os.environ, {}, clear=True), \
            mock.patch.object(wire, "HERE", os.path.join(td, "nfua-terminal")):
        t.eq(wire.library_dir(), None, "wire.library_dir returns None when no checkout is present")

    # CLI hooks via subprocess
    env_common = os.environ.get("NFUA_COMMON") or ""
    with tempfile.TemporaryDirectory() as td:
        cfg_file = os.path.join(td, "settings.json")
        sub_env = dict(os.environ, NFUA_TERMINAL_CONFIG=cfg_file)
        if env_common:
            sub_env["NFUA_COMMON"] = env_common

        r_help = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--help"],
                                capture_output=True, text=True, env=sub_env)
        t.eq(r_help.returncode, 0, "--help exits 0")
        t.ok("--cwd" in r_help.stdout and "--mode" in r_help.stdout, "--help documents flags")

        r_ver = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--version"],
                               capture_output=True, text=True, env=sub_env)
        t.eq(r_ver.returncode, 0, "--version exits 0")
        t.ok("nfua-terminal" in r_ver.stdout, "--version prints app name")

        r_keys = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--keys", "--json"],
                                capture_output=True, text=True, env=sub_env)
        t.eq(r_keys.returncode, 0, "--keys --json exits 0")
        keys_data = json.loads(r_keys.stdout)
        t.ok("mode" in keys_data and "safe_paste_warn" in keys_data, "--keys --json includes mode & safe_paste_warn")

        r_status = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--status"],
                                  capture_output=True, text=True, env=sub_env)
        t.eq(r_status.returncode, 0, "--status exits 0")
        st_data = json.loads(r_status.stdout)
        t.eq(st_data["mode"], "easy", "--status reports default easy mode")
        t.eq(st_data["helper_bar"], False, "--status reports default helper_bar False")

        # Real-home agent gate refusal test
        from nfua_common import automation
        marker = automation.prefixes()[0] + "TEST"
        real_home_env = dict(sub_env, **{marker: "1"})
        real_home_env.pop("NFUA_TERMINAL_CONFIG", None)
        r_refuse = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--set", "mode", "easy"],
                                  capture_output=True, text=True, env=real_home_env)
        t.ok(r_refuse.returncode != 0, "--set refuses mutation on real home inside agent session")


test_settings_and_winstate()
test_paste_guard()
test_split_model()
test_cheatsheet_and_editor()
test_theme_and_fonts()
test_cli_and_safety()

sys.exit(t.finish())
