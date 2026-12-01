#!/usr/bin/env python3
"""NOT RUN by the suite: a manual scratch runner for trying driver helpers by hand.
Scratch runner: tests/hidden.sh <dir> python3 tests/probe.py '<python code using drive helpers>'"""
import sys, os, time, json
sys.argv, code = sys.argv[:1], sys.argv[1]
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import drive as D
from drive import *
D.fake_bin(); fake = D.FakeExplorer(); fake.start(); D.populate(); proc = D.start_desktop()
try:
    exec(code)
finally:
    D.cmd("--quit", "--force")
    for p in D.procs:
        try: p.terminate()
        except OSError: pass
