#!/usr/bin/env python3
"""The menu uses the library's qRound and logical snapping (nfua_common 0.2.37, Wave C), not copies.

Screenless and Qt-free: the menu file is read as text (its syntax tree), never imported.
    - it asks for nfua_common 0.2.37 and takes qround / snap_logical from nfua_common.qt;
    - it defines no qround and no snapping of its own (the copies before Wave C);
    - logical_origin (the menu's edge -> mode rule, run from the file's own source with the
      library's snap_logical) gives the same answers as the menu's old copy at 8 scales, every
      bar edge, 4 monitor corners and every screen px of a stretch.
    python3 tests/lib_helpers_check.py [MENU.py]
"""
import ast
import math
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
MENU = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "nfua-startmenu.py")
from nfua_common.testing import qt_exit          # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402
from nfua_common import qt as nqt              # noqa: E402

t = Checks("startmenu library helpers")
src = open(MENU, encoding="utf-8").read()
tree = ast.parse(src)
top = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}

# ---- asks for the release that has the helpers (>= 0.2.37)
req = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
       and n.func.attr == "require" and getattr(n.func.value, "id", "") == "nfua_common"]
def _ver_ok(v):
    return isinstance(v, str) and tuple(int(p) for p in v.split(".") if p.isdigit()) >= (0, 2, 37)
t.ok(any(len(c.args) == 2 and _ver_ok(getattr(c.args[1], "value", "")) for c in req),
     "nfua_common.require(1, >= '0.2.37') is called", [ast.dump(c) for c in req])
imp = [n for n in tree.body if isinstance(n, ast.ImportFrom) and n.module == "nfua_common.qt"]
names = {a.name for n in imp for a in n.names}
t.ok({"qround", "snap_logical"} <= names, "qround and snap_logical come from nfua_common.qt", names)

# ---- no copies left
t.ok("qround" not in top, "no def qround of its own")
inner = [n.name for n in ast.walk(top.get("logical_origin", ast.Module(body=[], type_ignores=[])))
         if isinstance(n, ast.FunctionDef) and n.name != "logical_origin"]
t.eq(inner, [], "logical_origin has no snapping function of its own")
t.ok("logical_origin" in top and "snap_logical" in ast.unparse(top["logical_origin"]),
     "logical_origin calls the library's snap_logical")
own_snap = [n for n, f in top.items() if "floor" in ast.unparse(f) and "ceil" in ast.unparse(f) and "qround" in ast.unparse(f)]
t.eq(own_snap, [], "no other function in the menu snaps logical px itself")


# ---- same answers as the menu's copy before Wave C (kept here as the reference)
def old_qround(x):
    return int(x + 0.5) if x >= 0 else -int(-x + 0.5)


def old_logical_origin(geo, at, mon, dpr):
    edge = geo.get('edge')

    def pick(native, base, mode):
        tt = (native - base) / dpr
        cands = range(math.floor(tt) - 1, math.ceil(tt) + 2)
        px = {L: old_qround(L * dpr) for L in cands}
        want = native - base
        exact = [L for L in cands if px[L] == want]
        if exact:
            return min(exact, key=lambda L: abs(L - tt))
        if mode == 'le':
            return max(L for L in cands if px[L] <= want)
        if mode == 'ge':
            return min(L for L in cands if px[L] >= want)
        return min(cands, key=lambda L: (abs(px[L] - want), L))

    xmode = {'left': 'ge', 'right': 'le'}.get(edge, 'near')
    ymode = {'top': 'ge', 'bottom': 'le'}.get(edge, 'near')
    return pick(at[0], mon[0], xmode), pick(at[1], mon[1], ymode)


ns = {"snap_logical": nqt.snap_logical, "qround": nqt.qround}
if "logical_origin" in top:
    exec(compile(ast.Module(body=[top["logical_origin"]], type_ignores=[]), MENU, "exec"), ns)
new = ns.get("logical_origin")
t.ok(callable(new), "logical_origin taken from the menu file")
if callable(new):
    bad, n = [], 0
    for dpr in (1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5, 3.0):
        for edge in ("bottom", "top", "left", "right", None):
            for mon in ((0, 0), (3840, 0), (0, 2160), (-1920, 0)):
                for d in range(0, 400, 7):
                    at = (mon[0] + d, mon[1] + 2 * d + 3)
                    n += 1
                    a, b = new({"edge": edge}, at, mon, dpr), old_logical_origin({"edge": edge}, at, mon, dpr)
                    if a != b:
                        bad.append((dpr, edge, mon, at, a, b))
    t.eq(bad[:5], [], "logical_origin: the old copy's answers in all %d cases" % n)
for v in (22.5, -1.25, -1.5, 0.49999, 3.5, 7.0, -0.5):
    t.eq(nqt.qround(v), old_qround(v), "qround(%g) as the menu's old copy" % v)
qt_exit(t)
