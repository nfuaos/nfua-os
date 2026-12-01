"""Core dumps this suite caused, from the system journal (systemd-coredump's entries).

The suite's crash stand-ins die by SIGSEGV with RLIMIT_CORE = 1 byte, which makes the kernel skip
the core_pattern pipe: no systemd-coredump entry, nothing for Event Viewer's tray watcher.
`ours(since)` lists any entry since `since` (epoch seconds) whose command line names this suite."""
import json
import subprocess

MESSAGE_ID = "fc2e22bc6ee647b6b90729ab34a250b1"       # systemd-coredump's "process dumped core"
MARKERS = ("nfua-lk-", "nfua-lockscreen", "auth_nfua", "saver_nfua")


def ours(since):
    try:
        out = subprocess.run(["journalctl", "--no-pager", "-q", "--since", "@%d" % int(since), "-o", "json",
                              "MESSAGE_ID=" + MESSAGE_ID,
                              "--output-fields=COREDUMP_CMDLINE,COREDUMP_EXE,COREDUMP_PID,COREDUMP_SIGNAL_NAME"],
                             capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    found = []
    for line in out.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        text = "%s %s" % (d.get("COREDUMP_CMDLINE", ""), d.get("COREDUMP_EXE", ""))
        if any(m in text for m in MARKERS):
            found.append("%s %s %s" % (d.get("COREDUMP_PID"), d.get("COREDUMP_SIGNAL_NAME"), text.strip()))
    return found


if __name__ == "__main__":
    import sys
    rows = ours(float(sys.argv[1]))
    if rows is None:
        print("FAIL coredumps: journal not readable")
        print("coredumps: 0 passed, 1 failed")
        sys.exit(1)
    for r in rows:
        print("  " + r)
    print(("PASS" if not rows else "FAIL") + " no core dump from this suite in the journal (%d)" % len(rows))
    print("coredumps: %d passed, %d failed" % (0 if rows else 1, 1 if rows else 0))
    sys.exit(1 if rows else 0)
