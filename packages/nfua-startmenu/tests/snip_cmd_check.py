#!/usr/bin/env python3
"""The Print key's snipping tool while the menu is open (M3 W-FIX f): the package's `nfua-snip` (/usr/bin on
NFUA OS) is looked up before this PC's `snip` (~/.local/bin/snip); $NFUA_STARTMENU_PRINT_SCRIPT still wins; with
neither installed the old ~/.local/bin/snip. Screenless and Qt-free: print_script() and the two helpers it uses
are taken from the menu file's syntax tree and run against stand-in PATH folders and a throwaway HOME; this PC's
real PATH is only read.
    python3 tests/snip_cmd_check.py [MENU.py]
"""
import ast
import os
import pwd
import shutil
import stat
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
MENU = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "nfua-startmenu.py")
from nfua_common.testing.check import Checks   # noqa: E402
from nfua_common import apps                   # noqa: E402

t = Checks("startmenu Print key command")
src = open(MENU, encoding="utf-8").read()
tree = ast.parse(src)
top = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
names = [n for n in tree.body if isinstance(n, ast.Assign) and any(getattr(x, "id", "") == "SNIP_NAMES" for x in n.targets)]
t.ok("print_script" in top and names, "the menu has print_script() and SNIP_NAMES")
cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "PrintKey"), None)
script = [n for n in (cls.body if cls else []) if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "SCRIPT"]
t.ok(script and ast.unparse(script[0].value) == "print_script()", "PrintKey.SCRIPT = print_script()",
     script and ast.unparse(script[0].value))

work = tempfile.mkdtemp(prefix="nfua-startmenu-snipcmd-")
home, usr = os.path.join(work, "home"), os.path.join(work, "usr-bin")
local = os.path.join(home, ".local", "bin")
os.makedirs(home)
ns = {"os": os, "shutil": shutil, "HOME": home}
mod = ast.Module(body=names + [top[n] for n in ("_env", "app_command", "print_script") if n in top], type_ignores=[])
exec(compile(mod, MENU, "exec"), ns)
saved = {k: os.environ.get(k) for k in ("HOME", "PATH", "NFUA_STARTMENU_PRINT_SCRIPT", "WIN7MENU_PRINT_SCRIPT")}


def tool(folder, name):
    os.makedirs(folder, exist_ok=True)
    p = os.path.join(folder, name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)
    return p


try:
    t.eq(ns.get("SNIP_NAMES"), ("nfua-snip", "snip"), "nfua-snip is asked for first, then snip")
    for k in ("NFUA_STARTMENU_PRINT_SCRIPT", "WIN7MENU_PRINT_SCRIPT"):
        os.environ.pop(k, None)
    os.environ.update(HOME=home, PATH=usr)
    dev = tool(local, "snip")
    t.eq(ns["print_script"](), dev, "only snip installed (this PC's kind): Print runs snip")
    pkg = tool(usr, "nfua-snip")
    t.eq(ns["print_script"](), pkg, "nfua-snip installed too: the package's command wins")
    os.remove(dev)
    t.eq(ns["print_script"](), pkg, "NFUA OS (only /usr/bin/nfua-snip): Print runs nfua-snip")
    os.environ["NFUA_STARTMENU_PRINT_SCRIPT"] = "/x/own-snip"
    t.eq(ns["print_script"](), "/x/own-snip", "$NFUA_STARTMENU_PRINT_SCRIPT still wins")
    del os.environ["NFUA_STARTMENU_PRINT_SCRIPT"]
    os.remove(pkg)
    t.eq(ns["print_script"](), os.path.join(home, ".local/bin/snip"), "neither installed: the old ~/.local/bin/snip")
    # this PC: its real PATH and ~/.local/bin (read only) give the same command as the old lookup
    real_home = pwd.getpwuid(os.getuid()).pw_dir
    os.environ.update(HOME=real_home, PATH=saved["PATH"] or "")
    ns["HOME"] = real_home
    if apps.command("nfua-snip") is None:
        t.eq(ns["print_script"](), apps.command("snip") or os.path.join(real_home, ".local/bin/snip"),
             "this PC (no nfua-snip): Print runs the command the old lookup gave")
    else:
        print("NOTE this PC has an nfua-snip command: Print now runs it")
finally:
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    shutil.rmtree(work, ignore_errors=True)
sys.exit(t.finish())
