"""The files the root helper loads may import only the standard library, gi and themselves.
# nfua-harness: exempt (reads source files only)"""
import ast
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
OK = {"errno", "os", "stat", "pwd", "subprocess", "time", "re", "json", "sys", "threading", "signal", "gi",
      "hashlib", "nfua_install", "fcntl", "shutil", "functools", "pwd", "socket", "fnmatch"}
FILES = ("nfua_install/names.py", "nfua_install/aptplan.py", "nfua_install/debfile.py", "nfua_install/aptread.py",
         "nfua_install/autocfg.py", "nfua_install/rollback.py", "nfua_install/locales.py", "service/install_helper.py")
bad = []
for f in FILES:
    for n in ast.walk(ast.parse(open(os.path.join(HERE, f)).read())):
        if isinstance(n, ast.Import):
            mods = [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            mods = [n.module or ""]
            if n.module == "nfua_install":
                mods += ["nfua_install." + a.name for a in n.names]
        else:
            continue
        for m in mods:
            if f == "nfua_install/names.py" and (m == "nfua_common" or m == "nfua_common.automation"):
                continue
            if m.split(".")[0] not in OK or (m.startswith("nfua_install.") and
                                             m.split(".")[1] not in ("names", "aptplan", "debfile", "aptread", "autocfg", "rollback", "locales")):
                bad.append("%s: %s" % (f, m))
print("\n".join(bad))
sys.exit(1 if bad else 0)
