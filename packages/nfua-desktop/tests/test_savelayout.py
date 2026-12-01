"""How the desktop saves the few Explorer settings it may change (bridge.save_layout) and the
Explorer's side of it (the PROPS:CFG request).  Offscreen, private HOME, own socket and
settings file; nothing real is touched.     python3 tests/test_savelayout.py"""
import json, os, shutil, socket, sys, tempfile, threading, time
SB = tempfile.mkdtemp(prefix="w10d-sl-", dir=os.path.expanduser("~/.cache"))
H = SB + "/home"
for d in (".local/share", ".config", ".cache", "Desktop"):
    os.makedirs(H + "/" + d)
for k in ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER"):
    os.environ.pop(k, None)
CFG, SOCK = SB + "/cfg.json", SB + "/ex.sock"
os.environ.update(HOME=H, XDG_DATA_HOME=H + "/.local/share", XDG_CONFIG_HOME=H + "/.config",
                  XDG_CACHE_HOME=H + "/.cache", XDG_RUNTIME_DIR=SB, QT_QPA_PLATFORM="offscreen",
                  NFUA_EXPLORER_CONFIG=CFG, NFUA_EXPLORER_SERVER=SOCK, NFUA_DESKTOP_FENCE=H)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import wire  # noqa: E402
wire.setup()
json.dump({"view": "details", "props_order": ["a", "b"]}, open(CFG, "w"))
import bridge, core, explorer as X
from PyQt6.QtWidgets import QApplication
app = QApplication([])
fails = []
def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  " + repr(extra)), flush=True)
    if not cond:
        fails.append(name)
def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents(); time.sleep(0.01)
def in_thread(fn):
    out = []
    t = threading.Thread(target=lambda: out.append(fn())); t.start()
    while t.is_alive():
        app.processEvents(); time.sleep(0.01)
    pump(0.2)
    return out[0]
def on_disk():
    return json.load(open(CFG))

# ---- 1. no Explorer running: the change goes into a fresh read of the file
cfg = bridge.explorer_cfg()
stamp = os.stat(CFG).st_mtime_ns
bridge.save_layout(cfg)
check("nothing changed: file not written", os.stat(CFG).st_mtime_ns == stamp)
cfg["view"] = "tiles"; cfg["menu_seen"] = {"file": ["Open"]}; cfg.setdefault("menu_hidden", {}).setdefault("file", [])
bridge.save_layout(cfg)
check("other settings are never written", os.stat(CFG).st_mtime_ns == stamp and on_disk()["view"] == "details")
cfg["props_hidden"] = ["media"]
bridge.save_layout(cfg)
d = on_disk()
check("hidden Properties parts are saved", d.get("props_hidden") == ["media"], d)
check("the rest of the file is as it was", d["view"] == "details" and d["props_order"] == ["a", "b"] and "menu_seen" not in d, d)

# ---- 2. an Explorer too old for the request (answers plain OK): same fallback
asked = []
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); srv.bind(SOCK); srv.listen(4)
def old_explorer():
    while True:
        try:
            c, _ = srv.accept()
        except OSError:
            return
        asked.append(c.recv(65536).decode()); c.sendall(b"OK\n"); c.close()
threading.Thread(target=old_explorer, daemon=True).start()
cfg["menu_hidden"] = {"file": ["Share"]}
bridge.save_layout(cfg)
check("old Explorer is asked first", asked and asked[0].startswith("PROPS:CFG\t"), asked)
check("old Explorer: saved into the file", on_disk().get("menu_hidden") == {"file": ["Share"]}, on_disk())
srv.close(); os.unlink(SOCK)

# ---- 3. the real Explorer's server takes it over and saves it itself
ecfg = core.load_config(); X.__dict__["CFG"] = ecfg
ecfg["view"] = "list"                               # something only the Explorer knows
server = X.serve(ecfg, app)
cfg["props_hidden"] = []; cfg["props_order"] = ["b", "a"]
wrote = []
real = bridge._real_save
bridge._real_save = lambda c: wrote.append(c)
in_thread(lambda: bridge.save_layout(cfg))
bridge._real_save = real
check("running Explorer took the settings", ecfg.get("props_order") == ["b", "a"] and ecfg.get("props_hidden") == [], ecfg)
check("the desktop did not write the file itself", not wrote)
d = on_disk()
check("the Explorer saved them with its own settings", d.get("props_order") == ["b", "a"] and d.get("view") == "list", d)
before = len(X.windows)
ok = in_thread(lambda: bridge._hand_cfg({"view": "evil", "pins": [], "props_hidden": ["tags"]}))
check("only layout settings are accepted", ok and ecfg["view"] == "list" and ecfg.get("pins") != [] and ecfg["props_hidden"] == ["tags"], ecfg)
check("the request opens no Explorer window", len(X.windows) == before)
in_thread(lambda: bridge._hand_cfg("not json") if False else bridge.EXRUN.hand_over("PROPS:CFG\tnot json\n"))
check("a broken request changes nothing", ecfg["props_hidden"] == ["tags"] and len(X.windows) == before)
server.close()
print("%d failed" % len(fails), flush=True)
shutil.rmtree(SB, ignore_errors=True)
os._exit(1 if fails else 0)
