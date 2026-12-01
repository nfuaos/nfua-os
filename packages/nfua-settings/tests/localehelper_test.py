#!/usr/bin/env python3
"""Region > Add a format: the formats root helper (service/locale_helper.py) over D-Bus on a private dbus-daemon,
on a fake root (stand-in locale-gen, a SUPPORTED list), with a stand-in polkit; Settings' client (formathelper.py)
on top; the installer's --helper files. Never the system bus, never the real /, never sudo (no screen)."""
import ast
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "service"))
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    os.environ.pop(k)
import gpufix  # noqa: E402  (the private bus config)
import locale_helper as lh  # noqa: E402

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


T = tempfile.mkdtemp(prefix="nfua-settings-locale-")
R = os.path.join(T, "root")
GEN = r'''#!/bin/sh
root=$(dirname "$(dirname "$(realpath "$0")")")
printf '%s\n' "$*" >> "$root/gen-calls.log"
[ -f "$root/gen.fail" ] && { echo "Error: not possible" >&2; exit 1; }
echo "Generating locales (this might take a while)... $1 done"
'''
gpufix._w(os.path.join(R, "standin", "locale-gen"), GEN, 0o755)
gpufix._w(os.path.join(R, "usr/share/i18n/SUPPORTED"),
          "de_AT.UTF-8 UTF-8\nde_AT ISO-8859-1\nsr_RS.UTF-8@latin UTF-8\nuk_UA.UTF-8 UTF-8\nfr_FR@euro ISO-8859-15\n")
sock = os.path.join(R, "bus")
gpufix._w(os.path.join(R, "bus.conf"), gpufix.BUS_CONF % sock)
bus = subprocess.Popen(["dbus-daemon", "--config-file=" + os.path.join(R, "bus.conf"), "--nofork", "--nopidfile",
                        "--print-address=1"], stdout=subprocess.PIPE, text=True)
addr = bus.stdout.readline().strip()
svc = subprocess.Popen([sys.executable, os.path.join(HERE, "locale_svc.py"), "--bus", addr, "--root", R,
                        "--stop-pid", str(os.getpid()), "--lock-wait", "1"], stdout=subprocess.PIPE, text=True)
check("the stand-in helper is on the private bus", svc.stdout.readline().startswith("READY"))


def gdbus(method, *args, env=None):
    p = subprocess.run(["gdbus", "call", "--address", addr, "--dest", lh.BUS_NAME, "--object-path", lh.OBJ,
                        "--method", "%s.%s" % (lh.IFACE, method)] + list(args), capture_output=True, text=True,
                       timeout=30, env=env)
    return p.returncode, (p.stdout + p.stderr).strip()


def gen_calls():
    try:
        return open(os.path.join(R, "gen-calls.log")).read().splitlines()
    except OSError:
        return []


def polkit_calls():
    try:
        return [json.loads(x) for x in open(os.path.join(R, "polkit-calls.jsonl")) if x.strip()]
    except OSError:
        return []


try:
    rc, out = gdbus("GetInfo")
    check("GetInfo: the version", rc == 0 and '\\"version\\": \\"%s\\"' % lh.VERSION in out.replace('"', '\\"').replace('\\\\"', '\\"')
          or lh.VERSION in out, out)
    rc, out = gdbus("AddLocale", "de_AT")
    check("AddLocale de_AT: one fixed command, the checked full name only", rc == 0 and gen_calls() == ["de_AT.UTF-8"]
          and '"added": "de_AT.UTF-8"' in out.replace("\\", ""), out + str(gen_calls()))
    check("... polkit asked, interactive, for the add action", polkit_calls()[-1]["action"] == "io.github.nfuaos.locale.add"
          and polkit_calls()[-1]["interactive"] is True)
    rc, out = gdbus("AddLocale", "sr_RS@latin")
    check("a modifier name: its SUPPORTED form", rc == 0 and gen_calls()[-1] == "sr_RS.UTF-8@latin", str(gen_calls()))
    n_gen, n_pol = len(gen_calls()), len(polkit_calls())
    for bad in ("de_AT; rm -rf /", "../../etc", "de_AT.UTF-8", "xx_YY", "fr_FR@euro", "", "de_AT --purge",
                "a" * 40, "x" * 250, "\n" * 250, "de_AT\n", "-h"):
        rc, out = gdbus("AddLocale", json.dumps(bad))         # a quoted string (gdbus would read -h itself)
        check("refused before polkit: %r" % bad[:20], rc != 0 and "Invalid" in out, out[:160])
        if len(bad) > 200 and bad[0] == "x":
            check("long invalid input truncated to <=40 before formatting", "x" * 40 in out and "x" * 41 not in out, out[:160])
        if len(bad) > 200 and bad[0] == "\n":
            check("long newline input truncated to <=40 before %r", out.count("\\n") == 40, out[:200])
    check("... none ran the generator nor asked polkit", len(gen_calls()) == n_gen and len(polkit_calls()) == n_pol,
          str(gen_calls()[n_gen:]))
    gpufix._w(os.path.join(R, "polkit.json"), json.dumps({"add": "no"}))
    rc, out = gdbus("AddLocale", "uk_UA")
    check("polkit says no: NotAuthorized, nothing generated", rc != 0 and "NotAuthorized" in out and len(gen_calls()) == n_gen,
          out[:160])
    gpufix._w(os.path.join(R, "polkit.json"), json.dumps({"add": "yes"}))
    lockp = os.path.join(R, lh.LOCK_FILE.lstrip("/"))
    os.makedirs(os.path.dirname(lockp), exist_ok=True)
    with open(lockp, "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        rc, out = gdbus("AddLocale", "uk_UA")
    check("another add holds the lock: refused after the wait, nothing generated", rc != 0 and "another format" in out
          and len(gen_calls()) == n_gen, out[:160])
    gpufix._w(os.path.join(R, "gen.fail"), "1")
    rc, out = gdbus("AddLocale", "uk_UA")
    check("locale-gen fails: said so", rc != 0 and "locale-gen" in out, out[:160])
    os.remove(os.path.join(R, "gen.fail"))
    env = dict(os.environ, CLAUDECODE="1")
    rc, out = gdbus("AddLocale", "uk_UA", env=env)
    check("a caller from an automation session is refused", rc != 0 and "AutomationSession" in out, out[:160])
    log = open(os.path.join(R, "var/lib/nfua-settings/locale-changes.log")).read()
    check("post-auth requests are logged; pre-auth refusals are not",
          "added de_AT.UTF-8" in log and "added sr_RS.UTF-8@latin" in log
          and "invalid:" not in log and "refused (automation session" not in log
          and "xxxx" not in log and "de_AT; rm" not in log, log[-300:])
    # the helper's code: standard library + gi, no shell
    tree = ast.parse(open(os.path.join(ROOT, "service", "locale_helper.py")).read())
    mods = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)} | \
           {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    check("the helper imports only the standard library and gi", mods <= {"fcntl", "json", "os", "re", "subprocess",
                                                                          "sys", "threading", "time", "gi"}, str(mods))
    shell = [n for n in ast.walk(tree) if isinstance(n, ast.keyword) and n.arg == "shell"]
    check("never a shell", not shell)
    # Settings' client against it
    W = T
    os.environ["W"] = W
    os.environ["NFUA_SETTINGS_CALLS"] = os.path.join(T, "calls.log")
    os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = addr
    os.environ["NFUA_SETTINGS_LOCALE_HELPER"] = "1"
    import formathelper  # noqa: E402
    from gi.repository import GLib  # noqa: E402
    check("the client uses the helper's names", (formathelper.BUS_NAME, formathelper.OBJ, formathelper.IFACE) ==
          (lh.BUS_NAME, lh.OBJ, lh.IFACE))
    check("client: no reason to refuse on the test's own bus", formathelper.why_not() is None, str(formathelper.why_not()))
    got = []
    loop = GLib.MainLoop()
    formathelper.add("uk_UA", lambda err: (got.append(err), loop.quit()))
    GLib.timeout_add_seconds(20, loop.quit)
    loop.run()
    check("client: Add goes through the helper", got == [None] and gen_calls()[-1] == "uk_UA.UTF-8", str(got))
    os.environ["CLAUDECODE"] = "1"
    check("client: a Claude session gets the plain line", "desktop" in (formathelper.why_not() or ""))
    os.environ.pop("CLAUDECODE")
    os.environ["NFUA_SETTINGS_LOCALE_HELPER"] = "0"
    check("client: without the helper, the install step is named", "formats helper" in (formathelper.why_not() or ""))
    # the installer puts the four files in place (fake root) and reports the version
    FR = os.path.join(T, "fakeroot")
    os.makedirs(FR)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "W", "NFUA_SETTINGS_CALLS"))}
    env["NFUA_SETTINGS_INSTALL_ROOT"] = FR
    st = subprocess.run([sys.executable, os.path.join(ROOT, "install.py"), "--helper", "--status"], capture_output=True,
                        text=True, env=env, timeout=30).stdout
    check("install.py --helper --status names the formats helper's four files and its version",
          all(x in st for x in ("nfua-settings-locale-helper", "io.github.nfuaos.Locale1.service",
                                "io.github.nfuaos.Locale1.conf", "io.github.nfuaos.locale.policy"))
          and "version   missing /usr/local/libexec/nfua-settings/nfua-settings-locale-helper" in st, st)
finally:
    for p in (svc, bus):
        if p.poll() is None:
            p.terminate()                              # our own children, by pid
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
print("localehelper: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.exit(1 if fails else 0)
