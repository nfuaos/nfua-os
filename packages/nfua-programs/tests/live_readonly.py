"""One READ-ONLY pass over the real machine: list, protected set, a few simulations.

Nothing is changed: the run is marked read-only (NFUA_PROGRAMS_READONLY=1, required), the only
package-tool calls are dpkg-query, apt-cache policy and `apt-get -s` (a simulation, no root),
and no command of a real run is ever started. No window, no screen."""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
if os.environ.get("NFUA_PROGRAMS_READONLY") != "1" or os.environ.get("NFUA_PROGRAMS_ROOT"):
    sys.exit("FAIL live_readonly.py runs only with NFUA_PROGRAMS_READONLY=1 and without a sandbox root")

import wire      # noqa: E402,F401
from nfua_common.testing.check import Checks   # noqa: E402
import inventory  # noqa: E402
import protect   # noqa: E402
import tools     # noqa: E402
import uninstall  # noqa: E402

t = Checks("live")
t.ok(not tools.SANDBOX and tools.tool("apt-get") == "/usr/bin/apt-get", "the real tools, by fixed path")
t.eq(tools.may_change()[0], False, "this run may not change anything")
inv = inventory.scan()
prot = protect.Protection(inv)
prot.read_session()
prot.mark()
c = inv.counts()
print("# real machine: %s" % c)
print("# protected set: %s" % prot.summary())
t.ok(c["programs"] >= 10 and c["system_components"] > 500, "programs and system components found", c)
rows = [p for p in inv.programs if not p.system]
t.ok(all(p.name for p in rows), "every program has a name")
debs = [p for p in rows if p.kind == "deb"]
t.ok(all(p.version and p.installed for p in debs), "every package row has a version and a date",
     [p.name for p in debs if not (p.version and p.installed)])
for p in debs[:5]:
    out = subprocess.run(["/usr/bin/dpkg-query", "-W", "-f=${Version}", p.packages[0]], capture_output=True, text=True).stdout
    t.eq(p.version, out, "version of %s is what dpkg says" % p.packages[0])
pub = inventory.publishers([p.packages[0] for p in debs])
t.ok(len(pub) >= len(debs) // 2, "publishers come from the apt cache", "%d of %d" % (len(pub), len(debs)))
shell = [p for p in rows if p.kind == "shell"]
t.ok(shell and all(p.protected for p in shell), "the user's shell apps are listed and protected (%d)" % len(shell))
for name in ("xfwm4", "lightdm", "sudo", "apt", "dpkg", "systemd", "python3", "python3-pyqt6", "network-manager"):
    if name in inv.pkgs:
        t.ok(prot.why(name), "%s is in the protected set" % name)
kernels = [n for n in inv.pkgs if n.startswith("linux-image-")]
t.ok(kernels and all(prot.why(n) for n in kernels), "the installed kernels are protected")
nvidia = [n for n in inv.pkgs if n.startswith(("nvidia-driver", "libnvidia-gl"))]
t.ok(all(prot.why(n) for n in nvidia), "the NVIDIA driver packages are protected (%d)" % len(nvidia))
base = uninstall.baseline_orphans()
free = [p for p in debs if not p.protected][:3]
for p in free:
    pl = uninstall.plan(p, inv, prot, 10, {}, base)
    t.ok(pl.sim is not None and "-s" in pl.sim.command and pl.sim.rc == 0, "simulation of %s ran (%s)" % (
        p.packages[0], "would go with %d others" % len(pl.also) if pl.ok else "refused"))
    if pl.ok:
        a = uninstall.steps(pl)[0].argv
        t.ok(a[:2] == ["/usr/bin/pkexec", "--disable-internal-agent"] and a[5:7] == ["/usr/bin/apt-get", "remove"]
             and a[-1] in pl.names(),
             "... its command line is built (never started here)")
if "xfwm4" in inv.pkgs:
    pl = uninstall.plan(inv.find("deb:xfwm4"), inv, prot, 10, {}, base)
    t.ok(not pl.ok, "xfwm4 is refused on the real machine")
for p in rows:
    if p.kind in ("folder", "appimage") and not p.protected:
        pl = uninstall.plan(p, inv, prot, 10)
        t.ok(pl.ok and (pl.trash or pl.handoff), "%s: a Trash list or its own uninstaller" % p.name)
import cpucheck   # noqa: E402
chk = cpucheck.Checker()
if chk.known() and "avx2" in chk.flags:
    badged = [p.name for p in rows if (chk.gap(p) or {}).get("needs") in ("AVX2", "AVX", "SSE4.2", "FMA3")]
    t.eq(badged, [], "this processor has AVX2: no program is badged for AVX2 or less (read-only check)")
else:
    print("# processor without AVX2 or unknown: badge check skipped")
sys.exit(t.finish())
