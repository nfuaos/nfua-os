"""Settings and spoken names through the client (`--status / --get / --set / --do`, `--aliases`) in a
private settings folder; a Claude session / test harness without its own folder changes nothing."""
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

t = Checks("voice settings")
W = tempfile.mkdtemp(prefix="nfua-voice-settings-")
ENV = dict(os.environ, HOME=W, XDG_CONFIG_HOME=os.path.join(W, "config"), XDG_CACHE_HOME=os.path.join(W, "cache"),
           NFUA_VOICE_CONFIG_TEST="1")
for k in [k for k in ENV if k.startswith("NFUA_VOICE_") and k != "NFUA_VOICE_CONFIG_TEST"]:
    ENV.pop(k)


def cli(*args, env=None):
    r = subprocess.run(["/usr/bin/python3", os.path.join(ROOT, "nfua-voice"), *args], env=env or ENV,
                       capture_output=True, text=True, timeout=30)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


# --keys [--json] (audit H-30): the common table, without a file, the daemon or a display
from nfua_common import cli as wcli  # noqa: E402
import settings as S0  # noqa: E402
kenv = dict(ENV, QT_QPA_PLATFORM="xcb")
kenv.pop("DISPLAY", None)
rc, out, err = cli("--keys", env=kenv)
t.ok(rc == 0 and out == wcli.markdown_table(S0.KEYS) and out.startswith("| key | values | default | what it does |"),
     "--keys: the common key table", (rc, out[:200], err))
t.ok(all("| `%s` |" % k in out for k in S0.KEYS) and all("| `%s` |" % k in out for k in ("model", "language", "keys", "beam_size")),
     "--keys lists the settings")
rc, out, err = cli("--keys", "--json", env=kenv)
try:
    j = json.loads(out)
except ValueError:
    j = {}
t.ok(rc == 0 and list(j) == list(S0.KEYS) and j["beam_size"]["min"] == 1 and j["beam_size"]["max"] == 10
     and "base" in j["model"]["choices"] and j["add_alias"].get("action") is True, "--keys --json: kinds, limits, actions",
     (rc, out[:200], err))
t.eq(cli("--keys", "stray", env=kenv)[0], 2, "--keys with a stray word: usage")
t.ok(not os.path.exists(os.path.join(W, "config")), "--keys wrote nothing")
rc, out, err = cli("--status")
st = json.loads(out) if rc == 0 else {}
t.ok(rc == 0 and st["settings"]["language"] == "layout" and st["daemon"]["running"] is False,
     "--status: settings and the daemon's state", (rc, out, err))
t.eq(cli("--get", "model")[:2], (0, '"large-v3-turbo"'), "--get model: the default")
rc, out, err = cli("--set", "language", "uk")
t.eq(rc, 0, "--set language uk", err)
cfg = os.path.join(W, "config", "nfua", "voice", "settings.json")
t.eq(json.load(open(cfg)).get("language"), "uk", "written to ~/.config/nfua/voice/settings.json")
t.eq(cli("--get", "language")[1], '"uk"', "--get reads it back")
t.eq(cli("--set", "language", "klingon")[0], 1, "a value that is not allowed is refused")
t.eq(cli("--set", "idle_s=30", "max_s=20")[0], 0, "several at once")
t.eq(cli("--set", "bogus", "1")[0], 1, "an unknown key is refused")
rc, out, err = cli("--do", "add_alias", "work=folder:~/Work")
t.eq(rc, 0, "--do add_alias", err)
rc, out, err = cli("--do", "add_alias", "work=url:https://work.example/")
t.eq(json.loads(cli("--aliases")[1]), {"work": "url:https://work.example/"}, "--aliases; adding a name again replaces it")
t.eq(cli("--do", "remove_alias", "work")[0], 0, "--do remove_alias")
t.eq(json.loads(cli("--aliases")[1]), {}, "... gone")
t.eq(cli("--do", "remove_alias", "nothing")[0], 1, "removing a name that is not there is refused")
t.eq(cli("--do", "add_alias", "no target")[0], 1, "add_alias needs NAME=TARGET")
os.environ.update(XDG_CONFIG_HOME=os.path.join(W, "config"), HOME=W)
import settings  # noqa: E402
t.eq(settings.value("language"), "uk", "the daemon's view: the file")
os.environ["NFUA_VOICE_LANGUAGE"] = "en"
t.eq(settings.value("language"), "en", "$NFUA_VOICE_LANGUAGE wins (tests, one-off runs)")
del os.environ["NFUA_VOICE_LANGUAGE"]
env = dict(ENV)
env.pop("NFUA_VOICE_CONFIG_TEST")
rc, out, err = cli("--set", "language", "en", env=env)
t.ok(rc == 1 and "never changes" in err and json.load(open(cfg)).get("language") == "uk",
     "inside a harness without its own settings folder: --set refused, nothing written", err)
t.eq(cli("--do", "add_alias", "x=y", env=env)[0], 1, "... --do too")
shutil.rmtree(W, ignore_errors=True)
sys.exit(t.finish())
