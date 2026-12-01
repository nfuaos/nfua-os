"""This PC's real, read-only state: what the detection says about it, and that --plan, --system --dry-run
and --user --dry-run on the real sysfs change nothing (a test HOME, no fake root: the dry run never
needs root; sudo is a stand-in that only records a call)."""
import json
import os

from common import check, env_for, read, run, summary, workdir

from nfua_common import gpu
from nfua_hwsetup import detect

D = workdir("real")
env = env_for(D)                         # no NFUA_SYSROOT: the real /sys and /proc
rc, out = run(["--plan", "--json"], env)
try:
    js = json.loads(out)
except ValueError:
    js = {}
check(rc == 0 and js, "--plan --json on the real system", out[:300])
g = js.get("graphics", {})
parts = {p["id"]: p for p in js.get("system", [])}
user = js.get("user", {})
real = gpu.real_gpus(gpu.cards({"NFUA_GPU_ROOT": "/"}))
print("this computer: %s; laptop: %s; %d physical network interface(s)" % (
    g.get("reason"), g.get("laptop", {}).get("laptop"), js.get("network", {}).get("count", -1)))
if len(real) == 1 and real[0]["driver"] == "nvidia":
    check(g.get("verdict") == "none" and "one graphics processor" in g.get("reason", ""),
          "this PC (one nvidia GPU, no integrated GPU): not a hybrid laptop", g.get("reason"))
if g.get("verdict") == "none":
    for pid in ("xconf", "bridge"):
        p = parts.get(pid, {})
        check(p and not p.get("install") and not p.get("files") and not p.get("attrs") and not p.get("after"),
              "real system: %s plans nothing" % pid, p)
    check(not user.get("install"), "real system: the user part plans nothing", user)
if len(real) == 1 and real[0]["driver"] == "nvidia":
    # M-16: one NVIDIA card, not a hybrid laptop: no render-node override and no browser video features
    check(user.get("igpu") is None and user.get("video") is None and not user.get("install"),
          "this PC (one NVIDIA card): no render-node override, no browser video decoding flags (M-16)", user)
    rc, out = run(["--user", "--browser", "org.example.Browser=example-flags.conf", "--dry-run"], env)
    check(rc == 0 and "Nothing to do" in out and "Would write" not in out
          and not os.listdir(env["HOME"]),
          "this PC: --user --browser (what App Installer runs after a browser install) changes nothing", out)
n = detect.nics()
check(js.get("network", {}).get("count") == n["count"], "the network count matches sys/class/net")

rc, out = run(["--system", "--dry-run"], env)
check(rc == 0, "--system --dry-run on the real system exits 0", out)
if g.get("verdict") == "none":
    check("would write /etc/X11" not in out and "would write /etc/udev" not in out and "would set /sys" not in out,
          "--system --dry-run: no X, udev or sysfs step on this computer", out)
rc, out = run(["--user", "--dry-run"], env)
check(rc == 0 and ("Nothing to do" in out if g.get("verdict") == "none" else "dry run" in out),
      "--user --dry-run on the real system", out)
check(not os.listdir(env["HOME"]), "the dry runs wrote nothing in the test HOME", os.listdir(env["HOME"]))
check(read(os.path.join(D, "sudo-called")) is None, "sudo never called")

# ---------------------------------------------------------------- Wave C on this PC
reg = parts.get("regdomain", {})
if not n["wifi_phys"] and not any(x["kind"] == "wireless" for x in n["physical"]):
    check(reg and not reg.get("install") and not reg.get("files"), "this PC has no Wi-Fi adapter: the Wi-Fi country "
          "helper plans nothing", reg)
rc, out = run(["--system", "--dry-run", "--skip", "route"], env)
writes = sorted(l.strip() for l in out.splitlines() if l.strip().startswith(("would write", "would run", "would copy",
                                                                             "would set", "would remove")))
grub_here = os.path.exists("/etc/default/grub")
# state-aware: each GRUB name file is either still to write (planned) or installed by the user's launcher and
# current ("<file> is current", nothing written); update-grub only when a file would be written; a backup
# copy only of a file about to be written; never any route step
GRUB_FILES = {"/etc/default/grub.d/60-nfua-distributor.cfg": "644", "/etc/grub.d/06_nfua_menu_colors": "755"}
current = [f for f in GRUB_FILES if "  %s is current" % f in out.splitlines()]
todo = [f for f in GRUB_FILES if f not in current] if grub_here else []
want = sorted(["would write %s (%s)" % (f, GRUB_FILES[f]) for f in todo] + (["would run: update-grub"] if todo else []))
copies = [w for w in writes if w.startswith("would copy ")]
copies_ok = all(w.split()[2] in todo and w.split()[4].startswith("/var/backups/nfua-hwsetup/") for w in copies)
route_steps = [l for l in out.splitlines() if l.strip().startswith("would") and "route-heal" in l]
state = ("not set up (no GRUB)" if not grub_here else "installed and current" if not todo else
         "planned" if len(todo) == len(GRUB_FILES) else "partly current, the rest planned")
check(rc == 0 and [w for w in writes if w not in copies] == want and copies_ok and not route_steps
      and (not grub_here or "[skip] Dual network route protection" in out),
      "--system --dry-run --skip route on the real system: only the GRUB name part (drop-in + menu colours + "
      "update-grub; here: %s; the user's no to the route part holds)" % state, out)
rc, out = run(["--system", "--dry-run", "--skip", "route,distributor"], env)
check(rc == 0 and "would write" not in out and "would run" not in out and "Nothing to do on this computer" in out,
      "--system --dry-run --skip route,distributor on the real system: nothing at all to install", out)
check(not os.listdir(env["HOME"]), "the --skip dry run kept nothing in the test HOME", os.listdir(env["HOME"]))
for t in ("/", os.path.realpath(os.path.expanduser("~")), "/etc/.."):
    rc, out = run(["--distro", "--target", t, "--dry-run"], env)
    check(rc == 2 and "install.py --distro: --target" in out and "would write" not in out,
          "--distro refuses %s on this PC (the running root / its file system), even as a dry run" % t, out)
rc, out = run(["--distro", "--target", "/", "--dry-run", "--json"], env)
check(rc == 2 and json.loads(out).get("refused"), "--distro --target / --dry-run --json: refused, as JSON", out)

raise SystemExit(summary())
