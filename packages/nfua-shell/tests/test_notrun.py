#!/usr/bin/env python3
"""not_run_header(): a script whose header says it is not a test counts as listed (doctor check 11)."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nfua_shell as S

cases = [
    ('"""Not run by `win10shell --test`: a benchmark."""\n', True),
    ('#!/usr/bin/env python3\n"""\nNOT A TEST: manual screenshot tool."""\n', True),
    ('#!/bin/bash\n# Benchmark, not a test (manual timings).\n', True),
    ('"""Not a test (no checks): a picture tool."""\n', True),
    ('"""Checks the copy dialog; files that are not run here are skipped."""\n', False),
    ('"""Stress test: 40 checks."""\n# the slow ones are not run by default\n', False),
    ('\n' * 12 + '# not a test\n', False),            # only the first 10 lines count
]
fails = 0
with tempfile.TemporaryDirectory() as d:
    for i, (text, want) in enumerate(cases):
        p = os.path.join(d, "t%d.py" % i)
        with open(p, "w") as f:
            f.write(text)
        got = S.not_run_header(p)
        ok = got == want
        fails += not ok
        print("%s %r -> %s" % ("PASS" if ok else "FAIL", text.strip()[:50], got))
print("%d passed, %d failed" % (len(cases) - fails, fails))
sys.exit(1 if fails else 0)
