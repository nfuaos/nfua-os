"""The files the root helper loads may import only the standard library, gi and themselves.
# nfua-harness: exempt (reads source files only)"""
import ast
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
OK = {"errno", "os", "stat", "pwd", "subprocess", "time", "re", "json", "sys", "threading", "signal", "gi",
      "nfua_cleanup", "urllib"}
bad = []
for f in ("nfua_cleanup/guard.py", "nfua_cleanup/base.py", "nfua_cleanup/system.py", "service/cleanup_helper.py"):
    p = os.path.join(HERE, f)
    if not os.path.exists(p):
        continue
    for n in ast.walk(ast.parse(open(p).read())):
        if isinstance(n, ast.Import):
            mods = [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            mods = [n.module or ""]
            if n.module == "nfua_cleanup":
                mods += ["nfua_cleanup." + a.name for a in n.names]
        else:
            continue
        for m in mods:
            if m.split(".")[0] not in OK or (m.startswith("nfua_cleanup.") and
                                             m.split(".")[1] not in ("guard", "base", "system")):
                bad.append("%s: %s" % (f, m))
print("\n".join(bad))
sys.exit(1 if bad else 0)
