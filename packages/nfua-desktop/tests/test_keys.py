"""`desktop.py --keys [--json]` (audit H-30): the look keys' table without a running desktop and
without a screen, like the other shell apps' --keys (nfua_common.cli).  DISPLAY unset, throwaway
HOME and runtime folder, nothing started.
        python3 tests/test_keys.py"""
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import time

REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SB = tempfile.mkdtemp(prefix="nfd-keys-test-", dir=os.path.join(REAL_HOME, ".cache"))
H = SB + "/home"
os.makedirs(H + "/.config")
os.makedirs(SB + "/run", mode=0o700)
fails, count = [], [0]


def check(name, cond, extra=""):
    count[0] += 1
    if not cond or os.environ.get("V"):
        print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  " + repr(extra)[:500]), flush=True)
    if not cond:
        fails.append(name)


env = {k: v for k, v in os.environ.items()
       if not k.startswith(("WIN10DESKTOP_", "NFUA_DESKTOP_", "XDG_")) and k not in ("DISPLAY", "WAYLAND_DISPLAY")}
env.update(HOME=H, XDG_CONFIG_HOME=H + "/.config", XDG_CACHE_HOME=H + "/.cache", XDG_RUNTIME_DIR=SB + "/run",
           QT_QPA_PLATFORM="offscreen")


def desk(*args):
    t0 = time.monotonic()
    r = subprocess.run([sys.executable, os.path.join(ROOT, "desktop.py")] + list(args), env=env, cwd=ROOT,
                       capture_output=True, text=True, timeout=30)
    return r, time.monotonic() - t0


sys.path.insert(0, ROOT)
os.environ.update(HOME=H, XDG_CONFIG_HOME=H + "/.config", XDG_CACHE_HOME=H + "/.cache")
import wire  # noqa: E402,F401  (finds the library)
wire.setup()
import deskhooks as HK  # noqa: E402

r, took = desk("--keys")
rows = [ln for ln in r.stdout.splitlines() if ln.startswith("| `")]
check("--keys with no DISPLAY and no desktop: exit 0, at once", r.returncode == 0 and took < 3.0, (r.returncode, took, r.stderr[-300:]))
check("... prints the README table: one row per look key", len(rows) == len(HK.KEYS)
      and all(any(ln.startswith("| `%s` |" % k) for ln in rows) for k in HK.KEYS), r.stdout[:600])
r, took = desk("--keys", "--json")
try:
    data = json.loads(r.stdout)
except ValueError:
    data = None
check("--keys --json: exit 0, every key with kind / default / help", r.returncode == 0 and isinstance(data, dict)
      and set(data) == set(HK.KEYS) and all({"kind", "default", "help"} <= set(v) for v in data.values()),
      (r.returncode, r.stdout[:400], r.stderr[-300:]))
check("... wallpaper.style lists its choices", (data or {}).get("wallpaper.style", {}).get("choices")
      == ["fill", "fit", "stretch", "center", "tile", "span"], (data or {}).get("wallpaper.style"))
r, _ = desk("--keys", "extra")
check("--keys with a stray word: usage error, exit 2", r.returncode == 2 and "usage" in r.stderr, (r.returncode, r.stderr))
check("nothing was started or written: no socket, no settings file",
      not os.listdir(SB + "/run") and not os.path.exists(H + "/.config/nfua/desktop/config.json"),
      (os.listdir(SB + "/run"), os.listdir(H + "/.config")))

shutil.rmtree(SB, ignore_errors=True)
print("test_keys: %d checks, %d failed%s" % (count[0], len(fails), (": " + "; ".join(fails)) if fails else ""), flush=True)
sys.exit(1 if fails else 0)
