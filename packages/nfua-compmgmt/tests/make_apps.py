#!/usr/bin/python3
"""Build a stand-in apps folder for Computer Management's tests: one folder per hosted app, each
run file starting standin_app.py (with the hook, or without for the 'window' case), and a bin
folder with launchers that mark apps installed.

    make_apps.py DIR [--no-hook ID ...] [--installed ID ...] [--tree ID ...] [--pane ID ...]"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APPS = {"taskschd": ("nfua-tasksched", "run.py", "Task Scheduler"),
        "eventvwr": ("nfua-eventviewer", "eventviewer.py", "Event Viewer"),
        "devmgmt": ("nfua-devmgr", "run.py", "Device Manager"),
        "diskmgmt": ("nfua-diskmgmt", "run.py", "Disk Management"),
        "services": ("nfua-services", "run.py", "Services")}
LAUNCHERS = {"taskschd": "nfua-tasksched", "devmgmt": "nfua-devmgr",
             "diskmgmt": "nfua-diskmgmt", "services": "nfua-services"}


def main(argv):
    out = argv[0]
    opts = {}
    cur = None
    for a in argv[1:]:
        if a.startswith("--"):
            cur = a[2:]
            opts.setdefault(cur, [])
        elif cur:
            opts[cur].append(a)
    os.makedirs(os.path.join(out, "bin"), exist_ok=True)
    for sid, (folder, run, title) in APPS.items():
        d = os.path.join(out, "apps", folder)
        os.makedirs(d, exist_ok=True)
        hook = sid not in opts.get("no-hook", [])
        env = []
        if sid in opts.get("tree", []):
            env.append('os.environ["STANDIN_TREE"] = "1"')
        if sid in opts.get("pane", []):
            env.append('os.environ["STANDIN_PANE"] = "1"')
        if not hook:
            env.append('os.environ["STANDIN_HOOK"] = "0"')
        for m in opts.get("mode", []):
            if m.startswith(sid + "="):
                env.append('os.environ["STANDIN_MODE"] = %r' % m.split("=", 1)[1])
        with open(os.path.join(d, run), "w") as f:
            f.write("# stand-in %s%s\nimport os, sys\n%s\n"
                    "os.execv(sys.executable, [sys.executable, %r, %r, %r] + sys.argv[1:])\n"
                    % (title, "  (embed.parse( / embed.attach( hook)" if hook else "", "\n".join(env),
                       os.path.join(HERE, "standin_app.py"), sid, title))
        if sid in LAUNCHERS:
            p = os.path.join(out, "bin", LAUNCHERS[sid])
            with open(p, "w") as f:
                f.write("#!/bin/sh\nexit 0\n")
            os.chmod(p, 0o755)
    if "fsmgmt" in opts.get("installed", []):       # nfua-sharing installed: a launcher that logs its arguments
        p = os.path.join(out, "bin", "nfua-sharing")
        with open(p, "w") as f:
            f.write('#!/bin/sh\necho "nfua-sharing $*" >> "%s"\n' % os.path.join(out, "sharing.log"))
        os.chmod(p, 0o755)
    if "samba" in opts:                              # stand-in testparm / net (read-only commands)
        d = os.path.join(out, "samba")
        os.makedirs(d, exist_ok=True)
        docs = os.path.join(out, "Documents")
        os.makedirs(docs, exist_ok=True)
        conf = "# Global parameters\n[global]\n\tworkgroup = WORKGROUP\n\n[printers]\n\tcomment = All Printers\n" \
               "\tpath = /var/tmp\n\tprintable = Yes\n\n[print$]\n\tcomment = Printer Drivers\n\tpath = /var/lib/samba/printers\n"
        with open(os.path.join(d, "testparm"), "w") as f:
            # slow while the test's flag file is there (a slow program must not block the window)
            f.write("#!/bin/sh\n[ -n \"$STANDIN_SLOW_SAMBA\" ] && [ -e \"$STANDIN_SLOW_SAMBA\" ] && sleep 3\n"
                    "cat <<'X'\n%sX\n" % conf)
        with open(os.path.join(d, "net"), "w") as f:
            f.write("#!/bin/sh\n[ \"$1 $2\" = 'usershare info' ] || exit 1\ncat <<'X'\n[Documents]\npath=%s\n"
                    "comment=Alice's documents\nusershare_acl=Everyone:R,\nguest_ok=n\nX\n" % docs)
        for n in ("testparm", "net"):
            os.chmod(os.path.join(d, n), 0o755)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
