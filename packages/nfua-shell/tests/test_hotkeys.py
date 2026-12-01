#!/usr/bin/env python3
"""The doctor's check of Settings' keyboard-shortcut overlay, on stand-in --check output (never applies)."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nfua_shell as S

fails = total = 0


def check(name, ok, detail=""):
    global fails, total
    total += 1
    fails += not ok
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "  (%s)" % detail if not ok else ""))


P = "/commands/custom/"
out = json.dumps({"overlay": "~/.config/win10settings/hotkeys.json", "set": {}, "removed": [], "commands": [
    {"path": P + "<Alt>q", "keys": "Alt+Q", "command": "bright toggle", "program": "/usr/bin/bright", "exists": True},
    {"path": P + "<Alt>w", "keys": "Alt+W", "command": "parsec", "program": "/x/parsec", "exists": True},
    {"path": P + "<Alt>e", "keys": "Alt+E", "command": "twincmd", "program": "/x/twincmd", "exists": True},
    {"path": P + "<Alt>r", "keys": "Alt+R", "command": "gone-tool", "program": "gone-tool", "exists": False}]})
live = {P + "<Alt>q": "bright toggle", P + "<Alt>e": "something else", P + "<Alt>r": "gone-tool"}
name, bad, ok = S.hotkeys_overlay_check(out, live.get)
text = " | ".join(bad)
check("a command that matches the live channel and exists is fine", "Alt+Q" not in text, text)
check("a command missing from the live channel is reported", "Alt+W (parsec): not in the live channel" in text, text)
check("a command the live channel has changed is reported", "Alt+E: live 'something else'" in text, text)
check("a program that no longer exists is reported", "Alt+R: program gone-tool does not exist" in text, text)
name, bad, ok = S.hotkeys_overlay_check(json.dumps({"commands": []}), live.get)
check("an overlay without commands is fine", not bad and "0 command" in ok, ok)
name, bad, ok = S.hotkeys_overlay_check("not json", live.get)
check("no JSON from --check is a problem", bad, bad)
keep = S.HOTKEYS_OVERLAY
S.HOTKEYS_OVERLAY = "/nonexistent/hotkeys.json"
name, bad, ok = S.hotkeys_overlay_check()
check("no overlay file = OK (and nothing is run)", not bad and "no overlay" in ok, ok)
S.HOTKEYS_OVERLAY = keep
# root-owned helper copies (accounts): read-only check of install.py --status
H = "/usr/local/libexec/win10accounts/win10accounts-helper"
name, bad, ok = S.helper_copies_check(exists=lambda p: False)
check("no helper installed = OK", not bad and ok == "none installed", ok)
st = {"helper_current": False, "helper_files": {H: {"present": True, "current": False},
                                                 "/etc/dbus-1/system.d/x.conf": {"present": True, "current": True}}}
name, bad, ok = S.helper_copies_check(status_of=lambda a: json.dumps(st), exists=lambda p: True)
check("a stale helper copy is reported (never reinstalled)", len(bad) == 1 and H in bad[0] and "install.py --helper" in bad[0], bad)
st = {"helper_current": True, "helper_files": {H: {"present": True, "current": True}}}
name, bad, ok = S.helper_copies_check(status_of=lambda a: json.dumps(st), exists=lambda p: True)
check("a current copy is fine", not bad and "accounts current" in ok, ok)
# System Properties' sign-in importer (read-only --check)
check("importer not installed = no check", S.sysprop_signin_checks(exists=lambda p: False) == [])
ok_out = json.dumps({"import_all": True, "export": ["A", "B"], "skipped": {}, "path_after": ["/x"]})
c = S.sysprop_signin_checks(ok_out, 0, "eval \"$(nfua-sysprop-signin --sh)\"", exists=lambda p: True)
check("a working importer, imported by ~/.xsessionrc: no problem, no information", not c[0][1] and not c[1][1], c)
c = S.sysprop_signin_checks(json.dumps({"error": "ValueError: bad file"}), 1, "", exists=lambda p: True)
check("an error of --check is a problem", c[0][1] == ["ValueError: bad file"], c[0])
check("no import line in ~/.xsessionrc is information only", "does not import it yet" in " ".join(c[1][1]) and c[1][3], c[1])
c = S.sysprop_signin_checks(json.dumps({"export": [], "skipped": {"LD_PRELOAD": "refused"}}), 0, "nfua-sysprop-signin", exists=lambda p: True)
check("skipped names are listed as information", c[1][1] == ["skipped LD_PRELOAD: refused"], c[1])
c = S.sysprop_signin_checks(ok_out, 0, "eval \"$(win10sysprop-signin --sh)\"", exists=lambda p: True)
check("~/.xsessionrc with the old name: information that it still uses it", "by its old name" in " ".join(c[1][1]) and c[1][3], c[1])
check("the new command is preferred, the old one used when only it exists",
      S.installed("/n", "/o", lambda p: True) == "/n" and S.installed("/n", "/o", lambda p: p == "/o") == "/o"
      and S.installed("/n", "/o", lambda p: False) is None)
# the file dialog's install state (stand-in install.py --status)
check("file dialog not installed = no check", S.filedialog_checks(exists=lambda p: False) == [])
st = {"files": {"/a": "installed", "/b": "installed"}, "portals_conf": "/x/xfce-portals.conf",
      "filechooser_line": "org.freedesktop.impl.portal.FileChooser=win10;gtk;", "unit_load_state": "loaded"}
c = S.filedialog_checks(json.dumps(st), exists=lambda p: True)
check("all installed + FileChooser line: no problem, no information", not c[0][1] and not c[1][1], c)
st["files"]["/b"] = "missing"; st["filechooser_line"] = None
c = S.filedialog_checks(json.dumps(st), exists=lambda p: True)
check("a missing file is a problem", c[0][1] == ["/b: missing"], c[0])
check("no FileChooser line is information only", c[1][1] and c[1][3], c[1])
print("%d passed, %d failed" % (total - fails, fails))
sys.exit(1 if fails else 0)
