#!/usr/bin/python3
"""Quick look: start Computer Management on the hidden screen with stand-ins, show a node,
take a picture.  smoke.py OUTDIR NODE..."""
import json, os, subprocess, sys, time
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.environ["NFUA_COMMON"])
from nfua_common import instance
out = sys.argv[1]
W = os.environ.get("W") or os.path.join(os.environ["HOME"], "w")
fake = os.path.join(os.environ["HOME"], "fake")
subprocess.run([sys.executable, os.path.join(HERE, "make_apps.py"), fake, "--tree", "taskschd", "eventvwr",
                "--pane", "services", "taskschd", "eventvwr", "--no-hook", "devmgmt"], check=True)
env = dict(os.environ, NFUA_COMPMGMT_APPS=os.path.join(fake, "apps"), NFUA_COMPMGMT_BIN=os.path.join(fake, "bin"),
           NFUA_COMPMGMT_USERS_FIXTURE=os.path.join(HERE, "fixtures", "users.json"))
p = subprocess.Popen([sys.executable, os.path.join(ROOT, "run.py")], env=env)
sock = instance.socket_path("nfua-compmgmt")
for i in range(100):
    if instance.ask(sock, "PING", timeout=1) == "OK":
        break
    time.sleep(0.1)
for node in sys.argv[2:]:
    print(node, instance.ask(sock, "NODE\t" + node, timeout=3))
    time.sleep(2.5)
    st = json.loads(instance.ask(sock, "STATUS", timeout=3))
    print(json.dumps({k: st[k] for k in ("node", "hosted", "focus_owner", "actions_pane_visible", "status_text")}))
    subprocess.run([sys.executable, os.path.join(os.environ["NFUA_COMMON"], "nfua_common", "testing", "hidden.py"),
                    "--shot", os.path.join(out, "smoke-%s.png" % node.replace("/", "-").replace(":", "_"))])
print(instance.ask(sock, "QUIT", timeout=3))
p.wait(10)
print("rc", p.returncode)
