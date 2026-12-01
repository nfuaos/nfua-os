#!/usr/bin/python3
"""The doctor's M-49 check (Wave B2): no GUI code runs `sudo -n` for a change. A throwaway <apps> folder with
one git repo of stand-in files (Python, shell, C++; app code, tests, an installer, a root helper) is scanned
with sudo_change_findings(); nothing is run, the real repos are not read."""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import nfua_shell as W  # noqa: E402

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok    " + name)
    else:
        failed += 1
        print("FAIL  %s  %s" % (name, detail))


APP_PY = '''"""Docstring: runs sudo -n systemctl restart x (never counted)."""
import subprocess
# sudo -n systemctl restart x  (a comment)


def a(unit):
    subprocess.run(["sudo", "-n", "systemctl", "enable", unit])            # HIT systemctl enable


def b():
    subprocess.run(["sudo", "-n", "smartctl", "-H", "/dev/sda"])            # probe


def c(sudo):
    return [sudo, "-n", "dmidecode", "-t", "17"]                             # probe


def d(sudo, exe):
    return [sudo, "-n", "--", exe]                                           # HIT program from a variable


def e():
    print("run it as root: sudo -n python3 install.py --undo")              # a message


def f():
    print("Undo: "
          "sudo -n python3 install.py --undo")                               # implicit concatenation: a message


def g():
    subprocess.run("sudo -n systemctl restart nfua-x", shell=True)          # HIT command string


def h():
    subprocess.run(["sudo", "-n", "systemctl", "status", "x"])              # probe (read verb)


def i():
    subprocess.run(["sudo", "-n", "localectl", "set-locale", "LANG=x"])     # HIT


def j():
    subprocess.run(["pkexec", "systemctl", "start", "x"])                   # polkit: nothing


def k():
    subprocess.run(["sudo", "-n", "rm", "-f", "/etc/x"])  # sudo: read-only stand-in marker -> listed


LABEL = "Uses sudo -n localectl for the system language"                     # UI text, not a command


def m():
    subprocess.run(["sudo", "systemctl", "start", "x"])                     # plain sudo: not this check


def o():
    print("sudo -n %s%s" % ("x", "y"), "sudo -n <a program from a variable>")   # message / format text


def n(SUDO):
    return [SUDO, "-n"] + ["systemctl", "restart", "y"]                      # HIT (the rest is unknown)
'''

TOOL_SH = '''#!/bin/bash
# sudo -n systemctl restart x  (a comment)
echo "sudo -n systemctl restart x"
sudo -n systemctl restart nfua-x
sudo -n journalctl -b
if sudo -n true; then :; fi
x=$(sudo -n smartctl -H /dev/sda)
sudo -n "$PROG" --flag
'''

A_CPP = r'''// sudo -n systemctl start x  (a comment)
void f() { p.start(QStringLiteral("sudo"), {QStringLiteral("-n"), QStringLiteral("-E"), QStringLiteral("--"), found}); }
void g() { p.start(QStringLiteral("sudo"), {QStringLiteral("-n"), QStringLiteral("cat"), path}); }
void h() {
    QString program = QStringLiteral("sudo");   /* sudo -n */
    args << QStringLiteral("-n") << QStringLiteral("systemctl");
    args << verb << unit;
}
const char *msg = "use sudo -n here";
'''

EXCLUDED = {
    "tests/test_x.py": 'import subprocess\nsubprocess.run(["sudo", "-n", "rm", "-rf", "/x"])\n',
    "install.py": 'import subprocess\nsubprocess.run(["sudo", "-n", "install", "-m", "644", "a", "/etc/a"])\n',
    "helper/root_helper.py": 'import subprocess\nsubprocess.run(["sudo", "-n", "systemctl", "restart", "z"])\n',
}

with tempfile.TemporaryDirectory(prefix="nfua-shell-sudoscan-") as root:
    repo = os.path.join(root, "nfua-demo")
    files = {"app.py": APP_PY, "tool.sh": TOOL_SH, "src/a.cpp": A_CPP, "untracked.py": None, **EXCLUDED}
    for rel, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(repo, rel)), exist_ok=True)
        open(os.path.join(repo, rel), "w").write(text if text is not None else
                                                 'import subprocess\nsubprocess.run(["sudo", "-n", "reboot"])\n')
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    subprocess.run(["git", "init", "-q", repo], check=True, env=env)
    subprocess.run(["git", "-C", repo, "add"] + [f for f in files if f != "untracked.py"], check=True, env=env)

    bad, listed, probes, n = W.sudo_change_findings([{"dir": "nfua-demo"}], root=root)
    got = sorted(bad)
    want = sorted([
        "nfua-demo/app.py:7 (sudo -n systemctl enable)",
        "nfua-demo/app.py:19 (sudo -n <a program from a variable>)",
        "nfua-demo/app.py:32 (sudo -n systemctl restart)",
        "nfua-demo/app.py:40 (sudo -n localectl set-locale)",
        "nfua-demo/app.py:63 (sudo -n <a program from a variable>)",
        "nfua-demo/tool.sh:4 (sudo -n systemctl restart)",
        "nfua-demo/tool.sh:8 (sudo -n <a program from a variable>)",
        "nfua-demo/src/a.cpp:2 (sudo -n <a program from a variable>)",
        "nfua-demo/src/a.cpp:5 (sudo -n systemctl <verb from a variable>)",
    ])
    check("every change through sudo -n is found (Python list / name / string, shell, C++)", got == want,
          "\n  got  %s\n  want %s" % (got, want))
    check("read-only probes kept: smartctl, dmidecode, systemctl status, journalctl, true, smartctl, cat", probes == 7, probes)
    check("a `# sudo: read-only <why>` marker makes a listed exception", listed == [
        "nfua-demo/app.py:48 (sudo -n rm -f): stand-in marker -> listed"], listed)
    check("files scanned: app code only (tests, install.py, the root helper, untracked files left out)", n == 3, n)
    check("comments, docstrings, echo lines, messages and UI text never count",
          not [b for b in bad if b.split(":")[1].split(" ")[0] in ("1", "3", "23", "28", "51")]
          and not [b for b in bad if "tool.sh:2" in b or "tool.sh:3" in b or "a.cpp:1 " in b or "a.cpp:8" in b])

    for rel, want_scope in (("tests/x.py", "test"), ("x/tests/y.sh", "test"), ("test_a.py", "test"), ("a_test.py", "test"),
                            ("tools/test-sudo/sudo", "test"), ("install.py", "installer"), ("install_helper.py", "installer"),
                            ("helper/svc.py", "root helper"), ("usr/libexec/x/y", "root helper"),
                            ("uninstall.py", None), ("app.py", None), ("src/actions.cpp", None)):
        check("scope of %s: %s" % (rel, want_scope), W.sudo_scope("nfua-demo", rel) == want_scope, W.sudo_scope("nfua-demo", rel))
    check("the live image's files are its own case", W.sudo_scope("nfua-iso", "config/files/live/usr/bin/x") is not None
          and W.sudo_scope("nfua-iso", "build.py") is None)
    check("a listed read-only probe with a variable program (smartctl exe) stays listed",
          any(f == "nfua-settings" and r == "storage.py" for f, r, _w, _y in W.SUDO_LISTED))

check("the check is a dev-only code scan (skipped by --doctor --installed)", W.SUDO_CHECK in W.DEV_ONLY_CHECKS)
check("verdicts: systemctl without a verb counts; a read verb does not",
      W.sudo_verdict("systemctl", None) and W.sudo_verdict("systemctl", "show") is None
      and W.sudo_verdict("/usr/sbin/smartctl", "-H") is None and W.sudo_verdict("python3", "x.py"))

print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
