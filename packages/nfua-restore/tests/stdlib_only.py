"""The files the root helper loads may import only the standard library, gi and themselves (never
nfua_common, never Qt, never the client or the command line).
# nfua-harness: exempt (reads source files only)"""
import ast
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ROOT_MODULES = ("names", "config", "excludes", "packages", "engine", "boot", "auto", "console")
OK = {"errno", "os", "stat", "pwd", "subprocess", "time", "re", "json", "sys", "threading", "signal", "gi",
      "fcntl", "glob", "shutil", "ctypes", "getpass", "nfua_restore"}
bad = []
for f in ["nfua_restore/%s.py" % m for m in ROOT_MODULES] + ["service/restore_helper.py"]:
    p = os.path.join(HERE, f)
    for n in ast.walk(ast.parse(open(p).read())):
        if isinstance(n, ast.Import):
            mods = [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            mods = [n.module or ""]
            if n.module == "nfua_restore":
                mods += ["nfua_restore." + a.name for a in n.names]
        else:
            continue
        for m in mods:
            if m.split(".")[0] not in OK or (m.startswith("nfua_restore.") and m.split(".")[1] not in ROOT_MODULES):
                bad.append("%s: %s" % (f, m))
print("\n".join(bad))
sys.exit(1 if bad else 0)
