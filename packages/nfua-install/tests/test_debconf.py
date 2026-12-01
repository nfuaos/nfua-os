"""A package that asks its own licence question while it is set up (like the installer of the classic web
fonts): helper 1.2 serves debconf's passthrough socket and forwards the question; the stand-in apt-get speaks
that protocol like the real frontend. Accept installs; decline, no answer, the caller gone or Cancel keep
debconf's default (declined) and the install stops cleanly (what the job added removed again). Nothing is ever
pre-answered. The command line: a JSON "question" line, the answer on stdin. Stand-ins only.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
sys.path.insert(1, os.path.join(REPO, "service"))
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402

import busfix                                      # noqa: E402
import fixture                                     # noqa: E402
from nfua_install import aptplan, client           # noqa: E402

t = Checks("debconf")
W = tempfile.mkdtemp(prefix="nfua-install-dc-")
fx = fixture.build(W)
fx.apply_env()
bus = busfix.start(fx)
PKG, DEP, Q_TEXT, Q_ACC = "fonts-core-installer", "fetch-tool", "fonts-core/present-eula", "fonts-core/accepted-eula"
LICENCE = "END-USER LICENCE\n\nYou may use these fonts.\nYou may not sell them."
QUESTIONS = [{"name": Q_TEXT, "type": "note", "description": "Licence of the core fonts",
              "extended": LICENCE},
             {"name": Q_ACC, "type": "boolean", "description": "Do you accept the licence terms?", "default": "false"}]


def world(**extra):
    fx.reset()
    w = fx.world()
    w["packages"][PKG] = fixture.pkg(None, "3.8-1", "Installer for core fonts", depends=[DEP],
                                     debconf=QUESTIONS, needs_true=Q_ACC, **extra)
    w["packages"][DEP] = fixture.pkg(None, "1.0-1", "downloads files", auto=True)
    fx._write(w)


def req(op="install", pkgs=(PKG,)):
    return {"op": op, "packages": list(pkgs), "accept": {"remove": [], "downgrade": []}}


def job(answer, **kw):
    seen = []

    def ask(qs):
        seen.append(qs)
        return answer(qs) if callable(answer) else answer
    try:
        res = client.Client(bus.address).run(req(), on_question=ask, **kw)
        return res, seen, None
    except client.ServiceError as e:
        return None, seen, e


def s_real_debconf():
    """The REAL debconf passthrough frontend (perl, as this user, private debconf database in the test folder)
    against the helper's own socket server: accept, decline, Cancel."""
    if not os.path.exists("/usr/share/debconf/confmodule"):
        t.ok(True, "debconf not installed here: the real-frontend check is skipped")
        return
    import install_helper as ih
    d = os.path.join(W, "dc")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "debconf.conf"), "w") as f:
        f.write("Config: configdb\nTemplates: templatedb\n\nName: configdb\nDriver: File\nFilename: %s/config.dat\n\n"
                "Name: templatedb\nDriver: File\nMode: 644\nFilename: %s/templates.dat\n" % (d, d))
    with open(os.path.join(d, "templates"), "w") as f:
        f.write("Template: fonts-core/present-eula\nType: note\nDescription: Licence of the core fonts\n END-USER "
                "LICENCE\n .\n You may use these fonts.\n\nTemplate: fonts-core/accepted-eula\nType: boolean\n"
                "Default: false\nDescription: Do you accept the licence terms?\n Say yes to accept.\n")
    script = os.path.join(d, "config.sh")
    with open(script, "w") as f:
        f.write("#!/bin/sh\nset -e\n. /usr/share/debconf/confmodule\ndb_x_loadtemplatefile %s/templates fonts-core\n"
                "db_input critical fonts-core/present-eula || true\ndb_input critical fonts-core/accepted-eula || true\n"
                "db_go\ndb_get fonts-core/accepted-eula\necho \"RESULT=$RET\" >&2\n" % d)
    os.chmod(script, 0o755)
    for answer in ("true", "false", None):
        got = {}

        class Svc:
            conn = None

            def emit(self, name, args, sig):
                got["q"] = json.loads(args[2])
                if answer is None:
                    threading.Timer(0.3, srv.cancel).start()
                else:
                    threading.Timer(0.3, lambda: srv.take(args[1], {"fonts-core/accepted-eula": answer})).start()

            def progress(self, *a):
                pass

            def log(self, *a):
                pass

        class Job:
            token, uid, cancelled, sender = "a" * 32, os.getuid(), False, ":1.1"
        try:
            os.unlink(os.path.join(d, "config.dat"))
        except OSError:
            pass
        srv = ih.DebconfServer(Svc(), Job(), os.path.join(d, "run"))
        srv._caller_here = lambda: True
        env = {"PATH": "/usr/bin:/bin", "HOME": fx.home, "DEBCONF_SYSTEMRC": os.path.join(d, "debconf.conf"),
               "DEBIAN_FRONTEND": "passthrough", "DEBCONF_PIPE": srv.path}
        r = subprocess.run([script], env=env, capture_output=True, text=True, timeout=60)
        srv.stop()
        want = answer or "false"
        t.ok(r.returncode == 0 and "RESULT=%s" % want in r.stderr, "real debconf: answer %s -> the package reads %s"
             % (answer, want), r.stderr[-300:])
        q = got.get("q") or [{}, {}]
        t.ok(q[0].get("extended") == "END-USER LICENCE\n\nYou may use these fonts." and q[1].get("licence") and
             q[1].get("default") == "false", "real debconf: the licence text (paragraphs kept), the question marked "
             "as a licence, its default false", q)
        t.eq(srv.declined(), [] if answer == "true" else ["fonts-core/accepted-eula"], "declined() for %s" % answer)


def s_real_debconf_utf8():
    """M-130: APT_ENV uses C.UTF-8 so Perl Debconf::Encoding::to_Unicode() keeps UTF-8 bullets (\\xe2\\x80\\xa2)
    instead of wiping the EULA text to 0 bytes as LC_ALL=C did."""
    t.eq((aptplan.APT_ENV["LC_ALL"], aptplan.APT_ENV["LANG"]), ("C.UTF-8", "C.UTF-8"),
         "M-130: APT_ENV sets LC_ALL and LANG to C.UTF-8")
    if not os.path.exists("/usr/share/debconf/confmodule"):
        t.ok(True, "debconf not installed here: UTF-8 real-frontend check skipped")
        return
    import install_helper as ih
    d = os.path.join(W, "dc-utf8")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "debconf.conf"), "w") as f:
        f.write("Config: configdb\nTemplates: templatedb\n\nName: configdb\nDriver: File\nFilename: %s/config.dat\n\n"
                "Name: templatedb\nDriver: File\nMode: 644\nFilename: %s/templates.dat\n" % (d, d))
    bullet = "\u2022"
    assert bullet.encode("utf-8") == b"\xe2\x80\xa2"
    eula_tpl = ("Template: fonts-core/present-eula\nType: note\nDescription: Licence of the core fonts\n"
                " END-USER LICENCE\n .\n %s You may use these fonts.\n %s You may not sell them.\n\n"
                "Template: fonts-core/accepted-eula\nType: boolean\nDefault: false\n"
                "Description: Do you accept the licence terms?\n Say yes to accept.\n") % (bullet, bullet)
    with open(os.path.join(d, "templates"), "wb") as f:
        f.write(eula_tpl.encode("utf-8"))
    script = os.path.join(d, "config.sh")
    with open(script, "w") as f:
        f.write("#!/bin/sh\nset -e\n. /usr/share/debconf/confmodule\ndb_x_loadtemplatefile %s/templates fonts-core\n"
                "db_input critical fonts-core/present-eula || true\ndb_input critical fonts-core/accepted-eula || true\n"
                "db_go\n" % d)
    os.chmod(script, 0o755)
    got = {}

    class Svc:
        conn = None

        def emit(self, name, args, sig):
            got["q"] = json.loads(args[2])
            threading.Timer(0.2, lambda: srv.take(args[1], {"fonts-core/accepted-eula": "true"})).start()

        def progress(self, *a):
            pass

        def log(self, *a):
            pass

    class Job:
        token, uid, cancelled, sender = "b" * 32, os.getuid(), False, ":1.2"

    srv = ih.DebconfServer(Svc(), Job(), os.path.join(d, "run"))
    srv._caller_here = lambda: True
    env = aptplan.env({"PATH": "/usr/bin:/bin", "HOME": fx.home})
    env.update({"DEBCONF_SYSTEMRC": os.path.join(d, "debconf.conf"), "DEBIAN_FRONTEND": "passthrough",
                "DEBCONF_PIPE": srv.path})
    r = subprocess.run([script], env=env, capture_output=True, text=True, timeout=60)
    srv.stop()
    q = got.get("q") or [{}]
    ext = q[0].get("extended", "")
    t.ok(r.returncode == 0 and len(ext) > 0 and bullet in ext and "You may not sell them." in ext,
         "M-130: real debconf under APT_ENV (C.UTF-8) preserves UTF-8 bullet EULA text", (r.returncode, ext))


try:
    # accept
    world()
    res, seen, e = job({Q_ACC: "true"})
    t.ok(e is None and res["ok"], "accepted: installed", e and e.message)
    t.eq(len(seen), 1, "one question batch reached the caller")
    qs = seen[0] if seen else []
    t.eq([q["name"] for q in qs], [Q_TEXT, Q_ACC], "the licence text and the question, in the package's order")
    t.ok(qs and qs[0]["extended"] == LICENCE and qs[0]["type"] == "note", "the licence text arrives whole "
         "(line breaks kept)", qs and qs[0])
    t.ok(qs and qs[1]["licence"] and qs[1]["default"] == "false" and not qs[0]["licence"],
         "the yes / no question is marked as a licence; its default is the package's own (false)")
    t.eq((fx.pkgs()[PKG]["installed"], fx.pkgs()[PKG].get("state", "installed"), fx.pkgs()[PKG]["answers"][Q_ACC]),
         ("3.8-1", "installed", "true"), "installed and configured with the user's answer")
    t.eq(res.get("questions", [{}])[-1].get("answer"), "true", "the result lists what was asked and answered")
    real = [c for c in fx.calls("apt-get") if "-s" not in c["args"]]
    t.ok(real, "apt ran")

    # decline: stops cleanly, the job's additions go again
    world()
    res, seen, e = job({Q_ACC: "false"})
    t.ok(e is None and not res["ok"] and res.get("declined") == [Q_ACC], "declined: the job fails, says why", res)
    t.eq(sorted(res.get("cleaned", [])), sorted([PKG, DEP]), "what the install added was removed again")
    t.eq((fx.pkgs()[PKG]["installed"], fx.pkgs()[DEP]["installed"]), (None, None), "nothing left behind")
    t.ok("not accepted" in res.get("note", "") and "Nothing was changed" in res.get("note", ""), "the note says so",
         res.get("note"))
    # no answer at all: the default (decline), never an accept
    world()
    res, seen, e = job({})
    t.ok(e is None and res.get("declined") == [Q_ACC] and fx.pkgs()[PKG]["installed"] is None,
         "no answer: the package's default (declined), cleaned up", res)
    # a callback that fails: the same
    world()
    res, seen, e = job(lambda qs: 1 / 0)
    t.ok(e is None and res.get("declined") == [Q_ACC], "a failing caller: declined, never accepted")

    # Answer from someone else, a wrong token, a Claude caller: not taken
    world(slow=0)
    box = {}

    def slow_ask(qs):
        c2 = client.Client(bus.address)
        from gi.repository import GLib
        conn = c2.conn
        r = conn.call_sync(client.BUS_NAME, client.OBJ, client.IFACE, "Answer",
                           GLib.Variant("(sss)", ("f" * 32, "1", json.dumps({Q_ACC: "true"}))),
                           GLib.VariantType("(b)"), 0, 10000, None)
        box["wrong_token"] = r.unpack()[0]
        code = ("import sys, json; sys.path.insert(0, %r); from nfua_install import client\n"
                "from gi.repository import GLib\nc = client.Client(%r)\n"
                "try:\n r = c.conn.call_sync(client.BUS_NAME, client.OBJ, client.IFACE, 'Answer', "
                "GLib.Variant('(sss)', (%r, '1', json.dumps({%r: 'true'}))), GLib.VariantType('(b)'), 0, 10000, None)\n"
                " print(r.unpack()[0])\nexcept GLib.Error as e:\n print('refused' if 'AutomationSession' in str(e) else e)\n"
                ) % (REPO, bus.address, box.get("token", ""), Q_ACC)
        box["claude"] = subprocess.run([sys.executable, "-c", code], env=dict(os.environ, CLAUDE_X="1"),
                                       capture_output=True, text=True, timeout=60).stdout.strip()
        return {Q_ACC: "false"}
    res, seen, e = job(slow_ask)
    t.eq(box.get("wrong_token"), False, "an answer with another job's token is not taken")
    t.eq(box.get("claude"), "refused", "a Claude caller cannot answer a package's question")
    t.ok(res and res.get("declined"), "the real caller's answer counted (declined)")

    # Cancel while the question waits: defaults (declined), stops
    world()

    def cancel_ask(qs):
        tok = box["tok"]
        client.Client(bus.address).cancel(tok)
        time.sleep(0.5)
        return {Q_ACC: "true"}                            # too late: the job was cancelled
    tok = client.new_token()
    box["tok"] = tok
    r_ = req()
    r_["token"] = tok
    try:
        res = client.Client(bus.address).run(r_, on_question=cancel_ask)
        e = None
    except client.ServiceError as ex:
        res, e = None, ex
    t.ok(res is not None and not res["ok"] and res.get("declined") and fx.pkgs()[PKG]["installed"] is None,
         "Cancel while a licence waits = no answer: declined, nothing installed (the late 'true' is not taken)",
         res)

    # without the flag (an older caller): noninteractive, no question signal, the package's default
    world()
    try:
        res = client.Client(bus.address).run(req())
    except client.ServiceError as ex:
        res = None
    t.ok(res is not None and not res["ok"] and "questions" not in res, "no debconf flag: noninteractive as before")

    # the command line: a JSON question line, the answer on stdin (Settings' way)
    world()
    w = fx.world()
    w["packages"][PKG]["installed"] = "3.7-1"            # an update of it asks again
    fx._write(w)
    helper = os.path.join(fx.root, "usr/local/libexec/nfua-install")
    os.makedirs(helper, exist_ok=True)
    open(os.path.join(helper, "nfua-install-helper"), "w").write('VERSION = "1.2"\n')
    env = fx.env(NFUA_INSTALL_BUS_ADDRESS=bus.address, NFUA_INSTALL_DEV_INSTALL="0")
    p = subprocess.Popen([sys.executable, os.path.join(REPO, "run.py"), "--updates", "install", PKG, "--json-progress"],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
    rows, asked = [], None
    for line in p.stdout:
        d = json.loads(line)
        rows.append(d)
        if d["phase"] == "question":
            asked = d
            p.stdin.write(json.dumps({"answers": {Q_ACC: "true"}}) + "\n")
            p.stdin.flush()
    rc = p.wait(60)
    t.ok(asked and [q["name"] for q in asked["questions"]] == [Q_TEXT, Q_ACC], "CLI: a question line with both",
         asked)
    t.ok(rc == 0 and fx.pkgs()[PKG]["installed"] == "3.8-1", "CLI: answered on stdin, installed", rows[-1:])
    world()
    w = fx.world()
    w["packages"][PKG]["installed"] = "3.7-1"
    fx._write(w)
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--updates", "install", PKG, "--json-progress"],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env, timeout=120)
    last = json.loads(r.stdout.splitlines()[-1])
    t.ok(r.returncode == 1 and last["kind"] == "Declined" and last["declined"] == [Q_ACC],
         "CLI with no answer (stdin closed): declined, exit 1, kind Declined", last)
    t.eq(last.get("broken"), [PKG], "the end line names it in broken")
    t.ok("Not set up now: %s" % PKG in last["message"] and "install it again" in last["message"],
         "a declined UPDATE of an installed package: said plainly that it is not set up now", last["message"])
    t.eq([a for c in fx.calls("debconf-set-selections") for a in c["args"]], [], "debconf-set-selections never ran")
    src = open(os.path.join(REPO, "service/install_helper.py")).read() + open(os.path.join(REPO, "nfua_install/updates.py")).read()
    t.ok("debconf-set-selections" not in src and "accepted-mscorefonts" not in src, "no code pre-answers a licence")
    s_real_debconf()
    s_real_debconf_utf8()
finally:
    bus.stop()
    fixture.remove(W)
sys.exit(t.finish())
