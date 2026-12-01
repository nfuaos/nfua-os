"""Stand-ins for steam, nfua-gamemode, nfua-presets, nfua-overlay and xdg-open in the tests:
each call is logged to $NFUA_GAMES_TEST_CALLS; the few values they keep are in
$NFUA_GAMES_TEST_STATE. `steam steam://rungameid/<id>` starts a short process carrying
`AppId=<id>` on its command line (how the Game Library sees a running Steam game)."""
import json
import os
import subprocess
import sys

NAME = sys.argv[1]
ARGS = sys.argv[2:]
CALLS = os.environ.get("NFUA_GAMES_TEST_CALLS")
STATE = os.environ.get("NFUA_GAMES_TEST_STATE")


def log(text):
    if CALLS:
        with open(CALLS, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError, TypeError):
        return {}


def save(d):
    if STATE:
        with open(STATE, "w", encoding="utf-8") as f:
            json.dump(d, f)


st = state()
log("%s %s" % (NAME, " ".join(ARGS)))
if NAME == "steam":
    if ARGS == ["-shutdown"]:
        pid = st.get("steam_pid")
        if pid:
            import signal
            import time
            time.sleep(0.3)                      # Steam saves its files on the way out
            try:
                os.kill(int(pid), signal.SIGTERM)
            except OSError:
                pass
        sys.exit(0)
    for a in ARGS:
        if a.startswith("steam://rungameid/"):
            aid = a.rsplit("/", 1)[1]
            secs = os.environ.get("GAME_SECONDS", "2")
            subprocess.Popen([sys.executable, "-c", "import time,sys; time.sleep(float(sys.argv[1]))", secs,
                              "AppId=%s" % aid, os.environ.get("NFUA_GAMES_APPID_MARKER", "")], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    sys.exit(0)
if NAME == "xdg-open":
    sys.exit(0)
if NAME == "secret-tool":
    # a stand-in keyring in the test folder (never the real one); the secret itself is never logged
    store_f = os.path.join(os.path.dirname(STATE or "/nonexistent"), "standin-keyring.json")
    try:
        with open(store_f) as f:
            ring = json.load(f)
    except (OSError, ValueError):
        ring = {}
    op = ARGS[0] if ARGS else ""
    rest = [a for a in ARGS[1:] if not a.startswith("--label=")]
    key = "|".join(rest)
    if op == "store":
        ring[key] = sys.stdin.read().strip()
    elif op == "lookup":
        if key in ring:
            sys.stdout.write(ring[key])
            sys.exit(0)
        sys.exit(1)
    elif op == "clear":
        ring.pop(key, None)
    with open(store_f, "w") as f:
        json.dump(ring, f)
    sys.exit(0)
if NAME == "nfua-gamemode":
    if ARGS[:1] == ["--status"]:
        print(json.dumps({"on": bool(st.get("gm_on")), "frozen": []}))
    elif ARGS[:2] == ["--get", "cpu_mode"]:
        print(json.dumps(st.get("cpu_mode", "auto")))
    elif ARGS[:1] == ["--set"]:
        for a in ARGS[1:]:
            k, _, v = a.partition("=")
            st[k] = v
        save(st)
        print(json.dumps({"ok": True}))
    elif ARGS[:1] == ["--off"]:
        st["gm_on"] = False
        save(st)
    elif ARGS[:1] == ["--launch-option"]:
        import shutil
        print("MANGOHUD=1 MANGOHUD_CONFIG=read_cfg,no_display,output_folder=/tmp/x %s --run %%command%%"
              % shutil.which("nfua-gamemode"))
    elif ARGS[:1] == ["--run"]:
        cmd = ARGS[1:]
        r = subprocess.run(cmd)
        sys.exit(r.returncode)
    sys.exit(0)
if NAME == "nfua-presets":
    if ARGS[:1] == ["--list"]:
        print(json.dumps({"presets": [{"id": "max-fps", "name": "Max FPS", "colour": "#ff374b", "restore": False},
                                      {"id": "smooth", "name": "Max smoothness", "colour": "#a855f7", "restore": False},
                                      {"id": "normal", "name": "Normal", "colour": "#ffffff", "restore": True}]}))
    sys.exit(0)
if NAME == "nfua-overlay":
    if ARGS[:2] == ["--get", "hud_preset"]:
        if st.get("old_overlay"):
            print("nfua-overlay: unknown key 'hud_preset'", file=sys.stderr)
            sys.exit(1)
        print(json.dumps(st.get("hud_preset", "pro")))
    elif ARGS[:1] == ["--hud-env"]:
        if st.get("old_overlay"):
            print("nfua-overlay: unknown argument --hud-env (see --help)", file=sys.stderr)
            sys.exit(2)
        pre = ARGS[1] if len(ARGS) > 1 else ""
        if pre not in ("current", "minimal", "pro", "detailed", "custom"):
            print("nfua-overlay: unknown preset %r" % pre, file=sys.stderr)
            sys.exit(2)
        if pre == "current":
            pre = st.get("hud_preset", "pro")
        line = "fps,frametime,fps_metrics=avg+0.01+0.001,graphs=gpu_load+cpu_load,fps_only=0,custom_text_center=" + pre
        if st.get("leaky_hud_env"):
            line += ",no_display,fps_limit=30,toggle_hud=Shift_R+F12"
        print(line)
    elif ARGS[:1] == ["--set"]:
        for a in ARGS[1:]:
            k, _, v = a.partition("=")
            st[k] = v
        save(st)
    sys.exit(0)
sys.exit(3)
