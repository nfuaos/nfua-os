#!/usr/bin/env python3
"""catdoc's xls2csv / catppt (0.95) segfault when they read stdin (one core dump per file); extract.py gives
them the file as /dev/fd/N instead.  Stand-in tools plus the real ones on junk files; screenless, files only in
a private temp folder.

    python3 tests/test_extract_tools.py
"""
import os
import resource
import stat
import sys
import tempfile

TESTS = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, TESTS)
sys.path.insert(0, os.path.dirname(TESTS))
from harness import Check
import libpath  # noqa: F401
import config
import db
import extract

check = Check()


def main():
    resource.setrlimit(resource.RLIMIT_CORE, (1, 1))      # a failing tool must not reach the journal
    with tempfile.TemporaryDirectory(prefix="nfua-search-xt-") as d:
        # stand-in: prints its file argument; exits 139 (a crash) when it is asked to read stdin
        tool = os.path.join(d, "fake-xls2csv")
        with open(tool, "w") as fh:
            fh.write('#!/bin/sh\nfor a; do last=$a; done\ncase "$last" in /dev/fd/*) cat "$last";; *) exit 139;; esac\n')
        os.chmod(tool, os.stat(tool).st_mode | stat.S_IXUSR)
        data = os.path.join(d, "a.xls")
        with open(data, "w") as fh:
            fh.write("alpha;beta\ngamma;delta\n")
        fd = os.open(data, os.O_RDONLY)
        os.lseek(fd, 5, os.SEEK_SET)                       # the offset of the open file must not matter
        check(extract._tool([tool, "-q", "0"], fd, 10, 1000, by_path=True) == "alpha;beta\ngamma;delta\n",
              "by_path: the tool gets /dev/fd/N and reads the whole file")
        check(extract._tool([tool], fd, 10, 1000) == "", "stdin mode is unchanged (the stand-in crashes on it)")
        os.close(fd)
        # the real tools on junk: no crash (no exception), the file just has no text
        cfg = config.DEFAULTS["content"]
        for name, tools in (("junk.xls", "xls2csv"), ("junk.ppt", "catppt"), ("junk.doc", "catdoc")):
            if not extract.TOOLS.get(tools):
                print("  skipped: %s is not installed" % tools)
                continue
            p = os.path.join(d, name)
            with open(p, "wb") as fh:
                fh.write(b"this is not an office file")
            try:
                extract.extract(p, name, cfg)
                got = "text"
            except extract.Skip as e:
                got = e.state
            check(got == "text" if tools == "catdoc" else got in (db.C_EMPTY, db.C_FAILED),      # catdoc passes plain text through
                  "%s: junk -> %s, no crash" % (name, tools), got)
            # the process itself must have exited normally: run the same call by hand
            fd = os.open(p, os.O_RDONLY)
            argv = {"xls2csv": ["-d", "utf-8", "-q", "0"], "catppt": ["-d", "utf-8"], "catdoc": ["-d", "utf-8", "-w"]}[tools]
            import subprocess
            r = subprocess.run([extract.TOOLS[tools]] + argv + ["/dev/fd/%d" % fd], pass_fds=(fd,),
                               stdin=subprocess.DEVNULL, capture_output=True)
            os.close(fd)
            check(r.returncode >= 0, "%s by /dev/fd/N exits without a signal" % tools, r.returncode)
    return check.done()


if __name__ == "__main__":
    sys.exit(main())
