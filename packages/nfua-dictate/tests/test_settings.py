"""Settings through the client (`--status / --get / --set / --keys`) in a private settings folder; the flush
keys by name; a Claude session / test harness without its own folder changes nothing."""
from nfua_common.testing import require_harness; require_harness()  # noqa: E702

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("dictate settings")
W = tempfile.mkdtemp(prefix="nfua-dictate-settings-")
ENV = dict(os.environ, HOME=W, XDG_CONFIG_HOME=os.path.join(W, "config"), XDG_CACHE_HOME=os.path.join(W, "cache"),
           NFUA_DICTATE_CONFIG_TEST="1")
for k in [k for k in ENV if k.startswith("NFUA_DICTATE_") and k != "NFUA_DICTATE_CONFIG_TEST"]:
    ENV.pop(k)


def cli(*args, env=None):
    r = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, "nfua-dictate"), *args], env=env or ENV,
                       capture_output=True, text=True, timeout=30)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


rc, out, err = cli("--status")
st = json.loads(out) if rc == 0 else {}
t.ok(rc == 0 and st["settings"]["model"] == "large-v3" and st["daemon"]["running"] is False,
     "--status: settings and the daemon's state", (rc, out, err))
t.eq(cli("--set", "clip_restore_ms", "250")[0], 0, "--set clip_restore_ms 250")
cfg = os.path.join(W, "config", "nfua", "dictate", "settings.json")
t.eq(json.load(open(cfg)).get("clip_restore_ms"), 250, "written to ~/.config/nfua/dictate/settings.json")
t.eq(cli("--get", "clip_restore_ms")[1], "250", "--get reads it back")
t.eq(cli("--set", "beam_size", "50")[0], 1, "out of range: refused")
t.eq(cli("--set", "language=uk", "flush_keys=KP_0,F13,bogus")[0], 0, "several at once")
os.environ.update(HOME=W, XDG_CONFIG_HOME=os.path.join(W, "config"), XDG_CACHE_HOME=os.path.join(W, "cache"))
import settings  # noqa: E402
t.eq(settings.value("language"), "uk", "the daemon's view: the file")
os.environ["NFUA_DICTATE_LANGUAGE"] = "en"
t.eq(settings.value("language"), "en", "$NFUA_DICTATE_LANGUAGE wins")
del os.environ["NFUA_DICTATE_LANGUAGE"]
import dictated  # noqa: E402
t.eq([(hex(k), m) for k, m in dictated.flush_keys()], [("0xffb0", 0), ("0xffca", 0)],
     "flush keys by name; an unknown name is skipped")
# --keys: the settings table without a display or the daemon (audit H-30), the same words as every app
noscreen = {k: v for k, v in ENV.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
noscreen["NFUA_DICTATE_SOCK"] = os.path.join(W, "daemon.sock")
import time  # noqa: E402
t0 = time.monotonic()
rc, out, err = cli("--keys", env=noscreen)
t.ok(rc == 0 and out.startswith("| key |") and "`keys`" in out and "`flush_keys`" in out and time.monotonic() - t0 < 5,
     "--keys with no display: the key table, exit 0, at once", (rc, out[:200], err))
rc, out, err = cli("--keys", "--json", env=noscreen)
kj = json.loads(out) if rc == 0 else {}
t.eq(sorted(kj), sorted(settings.KEYS), "--keys --json: every settings key", (rc, err))
t.eq(kj.get("idle_s", {}).get("default"), 120, "--keys --json: defaults for editors")
t.eq(cli("--keys", "bogus", env=noscreen)[0], 2, "--keys with a stray word: usage, exit 2")
t.ok(not os.path.exists(noscreen["NFUA_DICTATE_SOCK"]), "--keys starts no daemon (no socket made)")
env = dict(ENV)
env.pop("NFUA_DICTATE_CONFIG_TEST")
rc, out, err = cli("--set", "log_text", "true", env=env)
t.ok(rc == 1 and "never changes" in err and json.load(open(cfg)).get("log_text") is None,
     "inside a harness without its own settings folder: refused, nothing written", err)
for marker in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
    e_m = {k: v for k, v in env.items() if k != "NFUA_HARNESS"}
    e_m[marker] = "1"
    rc_m, _, err_m = cli("--set", "log_text", "true", env=e_m)
    t.ok(rc_m == 1 and "never changes" in err_m, "--set refused under %s" % marker, err_m)
shutil.rmtree(W, ignore_errors=True)
sys.exit(t.finish())
