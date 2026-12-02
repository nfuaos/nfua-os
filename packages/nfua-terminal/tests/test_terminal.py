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
from nfua_terminal import (  # noqa: E402
    cheatsheet,
    paste_guard,
    prompt_state,
    safety,
    settings,
    shell_init,
    split_model,
    suggestions,
    theme_gtk,
)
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
        t.ok("mode" in keys_data and "safe_paste_warn" in keys_data and "suggestions" in keys_data,
             "--keys --json includes mode, safe_paste_warn & suggestions")

        r_status = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--status"],
                                  capture_output=True, text=True, env=sub_env)
        t.eq(r_status.returncode, 0, "--status exits 0")
        st_data = json.loads(r_status.stdout)
        t.eq(st_data["mode"], "easy", "--status reports default easy mode")
        t.eq(st_data["helper_bar"], False, "--status reports default helper_bar False")
        t.eq(st_data["suggestions"], True, "--status reports default suggestions True")

        r_set = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--set", "suggestions", "false"],
                               capture_output=True, text=True, env=sub_env)
        t.eq(r_set.returncode, 0, "--set suggestions false exits 0 on sandboxed config")
        r_get = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--get", "suggestions"],
                               capture_output=True, text=True, env=sub_env)
        t.eq(r_get.returncode, 0, "--get suggestions exits 0")
        t.eq(r_get.stdout.strip().lower(), "false", "--get suggestions reflects persisted false")

        # Real-home agent gate refusal test
        from nfua_common import automation
        marker = automation.prefixes()[0] + "TEST"
        real_home_env = dict(sub_env, **{marker: "1"})
        real_home_env.pop("NFUA_TERMINAL_CONFIG", None)
        r_refuse = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--set", "mode", "easy"],
                                  capture_output=True, text=True, env=real_home_env)
        t.ok(r_refuse.returncode != 0, "--set refuses mutation on real home inside agent session")


def test_osc133_and_safety_gates():
    import pty
    import termios

    st = prompt_state.PromptStateTracker()
    t.eq(st.in_prompt, False, "R26: initial in_prompt is False")
    t.eq(st.suppression_reason(), "not_in_prompt", "R26: suppressed before OSC 133;B")

    # Standard OSC 133 A -> B -> C -> D transitions via stream parser (including split chunks)
    st.feed_stream("\x1b]133;A\x07user@host:~$ ", cursor_pos=(0, 0))
    t.eq(st.phase, "prompt_start", "R26: OSC 133;A sets phase=prompt_start")
    t.eq(st.in_prompt, False, "R26: in_prompt still False between A and B")

    st.feed_stream("\x1b]133;", cursor_pos=(13, 0))
    st.feed_stream("B\x07", cursor_pos=(13, 0))
    t.eq(st.phase, "prompt_input", "R26: split-chunk OSC 133;B transitions to prompt_input")
    t.eq(st.in_prompt, True, "R26: in_prompt is True after OSC 133;B")
    t.eq(st.prompt_end_pos, (13, 0), "R26: prompt_end_pos captured at OSC 133;B")
    t.eq(st.can_suggest(), True, "R26: suggestions allowed at interactive prompt")

    # Command executed (C) and finished with exit code (D)
    st.feed_stream("\x1b]133;C\x07")
    t.eq(st.phase, "command_running", "R26: OSC 133;C transitions to command_running")
    t.eq(st.in_prompt, False, "R26: in_prompt is False while command executes")
    t.eq(st.suppression_reason(), "not_in_prompt", "R26: suppressed during foreground command")

    st.feed_stream("\x1b]133;D;42\x07")
    t.eq(st.phase, "command_done", "R26: OSC 133;D transitions to command_done")
    t.eq(st.last_exit_code, 42, "R26: OSC 133;D records exit code")
    t.eq(st.in_prompt, False, "R26: in_prompt remains False until next prompt B")

    # VTE termprop adapter
    st.on_vte_termprop("vte.shell.precmd", cursor_pos=(0, 2))
    t.eq(st.in_prompt, False, "R26: vte.shell.precmd sets prompt_start")
    st.on_vte_termprop("vte.ext.nfua.cmdstart", cursor_pos=(10, 2))
    t.eq(st.in_prompt, True, "R26: vte.ext.nfua.cmdstart enables prompt input")
    st.on_vte_termprop("vte.ext.nfua.ps2", cursor_pos=(2, 3))
    t.eq(st.in_prompt, False, "R26: vte.ext.nfua.ps2 pauses suggestions")
    st.on_vte_termprop("vte.ext.nfua.cmdstart", cursor_pos=(10, 4))
    t.eq(st.in_prompt, True, "R26: back at prompt")

    # Alt-screen buffer suppression
    st.feed_stream("\x1b[?1049h")
    t.eq(st.alt_screen, True, "R26: CSI ?1049h sets alt_screen=True")
    t.eq(st.suppression_reason(), "alt_screen", "R26: alt-screen suppresses suggestions")
    st.feed_stream("\x1b[?1049l")
    t.eq(st.alt_screen, False, "R26: CSI ?1049l clears alt_screen")
    st.on_osc133("B", cursor_pos=(10, 5))

    # PTY termios ~ECHO password suppression (flag unit + real PTY fd)
    canon_no_echo = termios.ICANON | termios.ISIG
    t.eq(st.suppression_reason(pty_lflag=canon_no_echo), "pty_no_echo",
         "R26: canonical ~ECHO (sudo/ssh/passwd) suppresses suggestions")
    raw_no_isig = 0
    t.eq(st.suppression_reason(pty_lflag=raw_no_isig), "pty_raw_mode",
         "R26: raw ~ISIG mode suppresses suggestions")
    readline_lflag = termios.ISIG  # bash readline (~ICANON, ~ECHO, ISIG)
    t.eq(st.suppression_reason(pty_lflag=readline_lflag), "",
         "R26: bash readline (~ICANON, ~ECHO, ISIG) allows suggestions")
    canon_echo = termios.ICANON | termios.ECHO | termios.ISIG
    t.eq(st.suppression_reason(pty_lflag=canon_echo), "",
         "R26: canonical ECHO allows suggestions")

    master_fd, slave_fd = pty.openpty()
    try:
        attrs = termios.tcgetattr(slave_fd)
        attrs[3] = (attrs[3] | termios.ICANON | termios.ISIG) & ~termios.ECHO
        termios.tcsetattr(slave_fd, termios.TCSANOW, attrs)
        t.eq(st.suppression_reason(pty_fd=master_fd), "pty_no_echo",
             "R26: real PTY fd with ~ECHO suppresses suggestions")
    finally:
        os.close(master_fd)
        os.close(slave_fd)

    # Password prompt line heuristics (defense in depth)
    for pw_line in (
        "[sudo] password for admin: ",
        "Password:",
        "Enter passphrase for key '/home/u/.ssh/id_ed25519': ",
        "Verification code: ",
        "PIN: ",
    ):
        t.eq(st.suppression_reason(current_line=pw_line), "password_prompt",
             "R26: password prompt heuristic suppresses %r" % pw_line)
    t.eq(st.suppression_reason(current_line="user@host:~/code$ git st"), "",
         "R26: normal prompt line passes password heuristic")

    # Readline reverse-i-search suppression (P2)
    for rline in (
        "(reverse-i-search)`git': git status",
        "(failed reverse-i-search)`zzz': ",
        "(fwd-i-search)`ls': ls -la",
    ):
        t.eq(st.suppression_reason(current_line=rline), "reverse_search",
             "R26: reverse-i-search line suppresses suggestions: %r" % rline)

    # Foreground child, disabled, unfocused, scrolled_up gates
    t.eq(st.suppression_reason(has_foreground_child=True), "foreground_running",
         "R26: foreground child suppresses suggestions")
    t.eq(st.suppression_reason(enabled=False), "disabled", "R26: disabled toggle suppresses suggestions")
    t.eq(st.suppression_reason(focused=False), "unfocused", "R26: unfocused pane suppresses suggestions")
    t.eq(st.suppression_reason(scrolled_up=True), "scrolled_up", "R26: scrolled-up view suppresses suggestions")


def test_suggestion_engine():
    import time

    with tempfile.TemporaryDirectory() as td:
        bin_dir = os.path.join(td, "bin")
        work_dir = os.path.join(td, "work")
        os.makedirs(bin_dir)
        os.makedirs(os.path.join(work_dir, "Documents"))
        os.makedirs(os.path.join(work_dir, "My Notes"))
        with open(os.path.join(work_dir, "report.txt"), "w") as f:
            f.write("ok\n")
        with open(os.path.join(work_dir, "space file.txt"), "w") as f:
            f.write("ok\n")

        for cmd in ("git", "ls", "clear", "ip", "ps", "grep", "apt", "systemctl", "nfua-shell", "sudo", "cat", "edit"):
            p = os.path.join(bin_dir, cmd)
            with open(p, "w") as f:
                f.write("#!/bin/sh\nexit 0\n")
            os.chmod(p, 0o755)

        hist_file = os.path.join(td, ".bash_history")
        with open(hist_file, "w") as f:
            f.write("#1700000001\n")
            f.write("git status --short\n")
            f.write("API_KEY=supersecret123\n")
            f.write("ls -la /tmp\n")
            f.write("git status --short\n")
            f.write("git commit -m 'update'\n")

        eng = suggestions.SuggestionEngine(history_path=hist_file, path_env=bin_dir)

        # History deduplication, recency ordering & secret filtering
        h_entries = eng.history.entries()
        t.eq(h_entries[0], "git commit -m 'update'", "R26: most recent history entry first")
        t.eq(h_entries.count("git status --short"), 1, "R26: duplicate history entries deduplicated")
        t.ok(all("API_KEY" not in e for e in h_entries), "R26: sensitive history lines filtered out")

        # History prefix + ghost text
        an_git = eng.analyze("git st", cwd=work_dir)
        t.eq(an_git.command_status, "valid", "R26: 'git' recognized as valid command")
        t.ok(an_git.ghost_suffix == "atus --short", "R26: ghost suffix extends 'git st' from recent history", an_git)
        t.ok(any(s.text == "git status --short" and s.source == "history" for s in an_git.suggestions),
             "R26: history match ranked in suggestions")
        t.ok(any(s.text == "git status" and s.source == "subcommand" for s in an_git.suggestions),
             "R26: curated git subcommand included with description")

        # Subcommand descriptions for sudo apt & nfua-shell
        an_apt = eng.analyze("sudo apt up", cwd=work_dir)
        t.ok(any(s.text == "sudo apt update" and "package" in s.description.lower() for s in an_apt.suggestions),
             "R26: sudo apt subcommand description returned")
        an_shell = eng.analyze("nfua-shell --st", cwd=work_dir)
        t.ok(any(s.text == "nfua-shell --status" for s in an_shell.suggestions),
             "R26: nfua-shell subcommand completion works")

        # Local filesystem path completion (dirs-only for cd, spaces escaped safely)
        an_cd = eng.analyze("cd doc", cwd=work_dir)
        t.ok(any(s.text == "cd Documents/" and s.source == "path" for s in an_cd.suggestions),
             "R26: case-insensitive path completion for cd returns Documents/")
        t.ok(not any("report.txt" in s.text for s in an_cd.suggestions),
             "R26: cd path completion suggests folders only")

        an_sp = eng.analyze("cat space", cwd=work_dir)
        t.ok(any(s.text == r"cat space\ file.txt" for s in an_sp.suggestions),
             "R26: spaces in path completions are safely shell-escaped", an_sp.suggestions)

        an_q = eng.analyze('cat "space', cwd=work_dir)
        t.ok(any(s.text == 'cat "space file.txt' for s in an_q.suggestions),
             "R26: open double quote preserved cleanly in path completion", an_q.suggestions)

        # Typo & familiar-alias 'Did you mean...' hints
        for typed, expected in (
            ("cls", "clear"),
            ("ipconfig", "ip a"),
            ("tasklist", "ps aux"),
            ("sl", "ls"),
            ("gti", "git"),
            ("gerp", "grep"),
            ("systmectl", "systemctl"),
        ):
            an_t = eng.analyze(typed, cwd=work_dir)
            t.eq(an_t.command_status, "typo", "R26: %r flagged as typo/alias" % typed, an_t)
            t.ok(an_t.did_you_mean and an_t.did_you_mean[0] == expected,
                 "R26: %r suggests %r" % (typed, expected), an_t.did_you_mean)
            t.ok(any(s.text == expected and s.source == "typo" for s in an_t.suggestions),
                 "R26: %r includes fix %r in suggestions" % (typed, expected))

        an_dir = eng.analyze("dir", cwd=work_dir)
        t.ok(an_dir.did_you_mean and an_dir.did_you_mean[0] == "ls -la",
             "R26: 'dir' offers helpful 'ls -la' suggestion", an_dir)

        an_unk = eng.analyze("zzzzunknowncmd", cwd=work_dir)
        t.eq(an_unk.command_status, "unknown", "R26: unrecognized command flagged as unknown")

        # Compound command segment completion
        an_comp = eng.analyze("echo ok && git st", cwd=work_dir)
        t.ok(any(s.text == "echo ok && git status" for s in an_comp.suggestions),
             "R26: compound segment after && preserves prefix cleanly", an_comp.suggestions)

        # P1-4: Leading env vars and leading whitespace do not corrupt command or typo replacements
        an_env_typo = eng.analyze("FOO=1 gti status", cwd=work_dir)
        t.eq(an_env_typo.command_status, "typo", "P1-4: FOO=1 gti status flagged as typo")
        t.ok(any(s.text == "FOO=1 git status" and s.source == "typo" for s in an_env_typo.suggestions),
             "P1-4: FOO=1 gti status replaces only command token -> 'FOO=1 git status'", an_env_typo.suggestions)

        an_ws_typo = eng.analyze("  gti status", cwd=work_dir)
        t.eq(an_ws_typo.command_status, "typo", "P1-4: leading whitespace '  gti status' flagged as typo")
        t.ok(any(s.text == "  git status" and s.source == "typo" for s in an_ws_typo.suggestions),
             "P1-4: '  gti status' preserves leading spaces -> '  git status'", an_ws_typo.suggestions)

        an_env_cmd = eng.analyze("FOO=1 gi", cwd=work_dir)
        t.ok(any(s.text == "FOO=1 git" for s in an_env_cmd.suggestions),
             "P1-4: 'FOO=1 gi' completes cleanly -> 'FOO=1 git'", an_env_cmd.suggestions)

        an_ws_cmd = eng.analyze("  gi", cwd=work_dir)
        t.ok(any(s.text == "  git" for s in an_ws_cmd.suggestions),
             "P1-4: '  gi' completes cleanly -> '  git'", an_ws_cmd.suggestions)

        # P2: Fuzzy 1-edit typo does not hijack valid command-position prefixes (e.g., 'cle' -> 'clear', not typo)
        an_pref = eng.analyze("cle", cwd=work_dir)
        t.eq(an_pref.command_status, "valid", "P2: partial valid prefix 'cle' stays valid, not fuzzy typo")
        t.eq(an_pref.did_you_mean, (), "P2: partial valid prefix does not trigger fuzzy typo hint")

        # P2: HistoryCache.record skips leading-whitespace commands (ignorespace)
        eng.record_session_command("  echo private_ignorespace")
        eng.record_session_command("echo normal_session_cmd")
        h_after = eng.history.entries()
        t.ok("echo normal_session_cmd" in h_after, "P2: normal session command recorded")
        t.ok(all("private_ignorespace" not in e for e in h_after),
             "P2: leading-whitespace command skipped by session history (ignorespace)")

        # PATH cache invalidation when a new executable is added
        new_tool = os.path.join(bin_dir, "nfua-custom-tool")
        with open(new_tool, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(new_tool, 0o755)
        now = time.time() + 2
        os.utime(bin_dir, (now, now))
        an_new = eng.analyze("nfua-cust", cwd=work_dir)
        t.ok(any(s.text == "nfua-custom-tool" for s in an_new.suggestions),
             "R26: PATH cache detects newly added executable via directory mtime")

        # Line edit byte calculation (suffix append vs typo replacement)
        t.eq(suggestions.compute_line_edit_bytes("git st", "git status"), b"atus",
             "R26: pure suffix edit emits suffix bytes only")
        t.eq(suggestions.compute_line_edit_bytes("gti", "git"), b"\x7f\x7fit",
             "R26: typo replacement emits minimal DEL backspaces + corrected suffix")
        t.eq(suggestions.compute_line_edit_bytes("cls", "clear"), b"\x7fear",
             "R26: alias replacement emits minimal DEL + suffix")

        # Bounded performance check on a large (> 1 MB) history file
        big_hist = os.path.join(td, ".big_history")
        with open(big_hist, "w") as f:
            for i in range(40000):
                f.write("echo line_number_%05d_padding_text_here\n" % i)
            f.write("git log --oneline -5\n")
        big_eng = suggestions.SuggestionEngine(history_path=big_hist, path_env=bin_dir)
        t0 = time.monotonic()
        an_big = big_eng.analyze("git l", cwd=work_dir)
        dt_ms = (time.monotonic() - t0) * 1000.0
        t.ok(any(s.text == "git log --oneline -5" for s in an_big.suggestions),
             "R26: bounded reader captures recent entries at end of >1MB history")
        t.ok(dt_ms < 250.0, "R26: >1MB history read + analysis completes quickly (%.1f ms)" % dt_ms)


def test_shell_init_script():
    script = shell_init.build_bash_init_script()
    for needle in (
        "133;A",
        "133;B",
        "133;C",
        "133;D",
        "vte.shell.precmd",
        "vte.ext.nfua.cmdstart!",
        "vte.ext.nfua.ps2!",
        "vte.shell.preexec",
        "vte.shell.postexec",
        "completion-ignore-case on",
        "history-search-backward",
        "history-search-forward",
        ".bashrc",
    ):
        t.ok(needle in script, "R26: bash init script contains %r" % needle)

    with tempfile.TemporaryDirectory() as td:
        rc_path = shell_init.ensure_bash_init_file(base_dir=td)
        t.ok(rc_path and os.path.isfile(rc_path), "R26: ensure_bash_init_file creates init script")
        mode = os.stat(rc_path).st_mode & 0o777
        t.eq(mode, 0o600, "R26: bash init script has mode 0600")
        chk = subprocess.run(["/bin/bash", "-n", rc_path], capture_output=True, text=True)
        t.eq(chk.returncode, 0, "R26: generated bash init script passes `bash -n` syntax check", chk.stderr)

        argv_bash = shell_init.build_shell_argv("/bin/bash", base_dir=td)
        t.eq(argv_bash, ["/bin/bash", "--rcfile", rc_path, "-i"],
             "R26: build_shell_argv wraps interactive bash with --rcfile")
        argv_explicit = shell_init.build_shell_argv("/bin/bash", explicit_argv=["htop", "-u", "root"], base_dir=td)
        t.eq(argv_explicit, ["htop", "-u", "root"],
             "R26: build_shell_argv leaves explicit -e command argv untouched")

        # P1-1: Refuse symlinked dir, loose-permission dir, and symlinked target file
        real_sub = os.path.join(td, "real_sub")
        os.makedirs(real_sub, mode=0o700)
        sym_dir = os.path.join(td, "sym_dir")
        os.symlink(real_sub, sym_dir)
        t.eq(shell_init.ensure_bash_init_file(base_dir=sym_dir), None,
             "P1-1: ensure_bash_init_file refuses symlinked base_dir")

        loose_dir = os.path.join(td, "loose_dir")
        os.makedirs(loose_dir, mode=0o755)
        os.chmod(loose_dir, 0o755)
        t.eq(shell_init.ensure_bash_init_file(base_dir=loose_dir), None,
             "P1-1: ensure_bash_init_file refuses loose-permission base_dir (0755)")

        sym_target_dir = os.path.join(td, "sym_target_dir")
        os.makedirs(sym_target_dir, mode=0o700)
        victim = os.path.join(td, "victim.txt")
        with open(victim, "w") as vf:
            vf.write("KEEP_ME\n")
        os.symlink(victim, os.path.join(sym_target_dir, "nfua-bash-init.sh"))
        t.eq(shell_init.ensure_bash_init_file(base_dir=sym_target_dir), None,
             "P1-1: ensure_bash_init_file refuses symlinked rcfile target")
        with open(victim, "r") as vf:
            t.eq(vf.read(), "KEEP_ME\n", "P1-1: symlink victim file untouched")

        # Loose-permission existing regular rcfile is NOT reused as-is; replaced atomically with 0600
        loose_file_dir = os.path.join(td, "loose_file_dir")
        os.makedirs(loose_file_dir, mode=0o700)
        lf_path = os.path.join(loose_file_dir, "nfua-bash-init.sh")
        with open(lf_path, "w") as lf:
            lf.write(script)
        os.chmod(lf_path, 0o644)
        fixed_rc = shell_init.ensure_bash_init_file(base_dir=loose_file_dir)
        t.eq(fixed_rc, lf_path, "P1-1: loose-permission rcfile replaced safely")
        t.eq(os.lstat(fixed_rc).st_mode & 0o777, 0o600, "P1-1: replaced rcfile tightened to 0600")

        # Default fallback dir hijacked by symlink falls back to private 0700 mkdtemp
        fake_tmp = os.path.join(td, "fake_tmp")
        os.makedirs(fake_tmp, mode=0o700)
        hijack = os.path.join(fake_tmp, "nfua-terminal-%d" % os.getuid())
        os.symlink(real_sub, hijack)
        old_fb = shell_init._FALLBACK_RUNTIME_DIR
        shell_init._FALLBACK_RUNTIME_DIR = None
        try:
            with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": "", "NFUA_TERMINAL_RUNTIME_DIR": ""}), \
                    mock.patch.object(shell_init.tempfile, "gettempdir", return_value=fake_tmp):
                fb_rc = shell_init.ensure_bash_init_file()
                t.ok(fb_rc is not None and os.path.isfile(fb_rc),
                     "P1-1: hijacked /tmp runtime dir falls back to private mkdtemp")
                t.ok(os.path.dirname(fb_rc) != hijack,
                     "P1-1: fallback rcfile not placed inside hijacked symlink dir")
                t.eq(os.lstat(os.path.dirname(fb_rc)).st_mode & 0o077, 0,
                     "P1-1: fallback mkdtemp dir is strictly 0700")
                t.eq(os.lstat(fb_rc).st_mode & 0o777, 0o600,
                     "P1-1: fallback rcfile is strictly 0600")
                if shell_init._FALLBACK_RUNTIME_DIR and os.path.isdir(shell_init._FALLBACK_RUNTIME_DIR):
                    import shutil
                    shutil.rmtree(shell_init._FALLBACK_RUNTIME_DIR, ignore_errors=True)
        finally:
            shell_init._FALLBACK_RUNTIME_DIR = old_fb

        # P1-2: Live bash --rcfile -i with string PROMPT_COMMAND ("foo; ", "# comment") and array (foo bar)
        for case_name, bashrc_body, expect_marker in (
            (
                "trailing_semicolon_space",
                'foo() { printf "FOO_RAN\\n"; }\nPROMPT_COMMAND="foo; "\n',
                "FOO_RAN",
            ),
            (
                "trailing_comment",
                'PROMPT_COMMAND="# just a comment"\n',
                "133;A",
            ),
            (
                "array_prompt_command",
                'foo() { printf "ARR_FOO\\n"; }\nbar() { printf "ARR_BAR\\n"; }\nPROMPT_COMMAND=(foo bar)\n',
                "ARR_BAR",
            ),
        ):
            case_home = os.path.join(td, "home_" + case_name)
            os.makedirs(case_home, mode=0o700)
            with open(os.path.join(case_home, ".bashrc"), "w") as bf:
                bf.write(bashrc_body)
            env_live = {
                "HOME": case_home,
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "TERM": "xterm-256color",
            }
            res = subprocess.run(
                ["/bin/bash", "--rcfile", rc_path, "-i"],
                input="echo LIVE_PC_OK\nexit\n",
                capture_output=True,
                text=True,
                env=env_live,
                timeout=10,
            )
            combined = res.stdout + res.stderr
            t.eq(res.returncode, 0, "P1-2: live bash exits 0 for PROMPT_COMMAND case %s" % case_name, combined)
            t.ok("syntax error" not in combined.lower(),
                 "P1-2: zero syntax errors for PROMPT_COMMAND case %s" % case_name, combined)
            t.ok("LIVE_PC_OK" in combined and expect_marker in combined,
                 "P1-2: PROMPT_COMMAND hook & command ran for %s" % case_name, combined)
            t.ok("133;D;0" in combined,
                 "P1-2: __nfua_prompt_command emitted OSC 133;D;0 for %s" % case_name, combined)


test_settings_and_winstate()
test_paste_guard()
test_split_model()
test_cheatsheet_and_editor()
test_theme_and_fonts()
test_cli_and_safety()
test_osc133_and_safety_gates()
test_suggestion_engine()
test_shell_init_script()

sys.exit(t.finish())
