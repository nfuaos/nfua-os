#!/usr/bin/python3
# nfua-harness: exempt (started by test_neutral with a clean environment on purpose; writes only the file its caller names)
"""Helper of test_neutral.py: a process that turns Qt scaling off and then starts programs.
   scale_child.py <library root> <file for restart.launch's output>"""
import subprocess
import sys
import time

sys.path.insert(0, sys.argv[1])
from nfua_common import restart, scale

scale.qt_scaling_off("nfua-x")
SHOW = ("import os; print(os.environ.get('QT_SCREEN_SCALE_FACTORS'), os.environ.get('QT_ENABLE_HIGHDPI_SCALING'), "
        "os.environ.get('NFUA_X_SCALE'), os.environ.get('NFUA_COMMON_ENV_SAVED') is not None)")
GRAND = ("import sys; sys.path.insert(0, %r); from nfua_common import scale; e = scale.child_env(); "
         "print(e.get('QT_SCREEN_SCALE_FACTORS'), e.get('QT_ENABLE_HIGHDPI_SCALING'))" % sys.argv[1])


def out(code, **kw):
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, **kw).stdout.strip()


print("leak", out(SHOW))                                   # the plain way: inherits what the app set
print("child", out(SHOW, env=scale.child_env()))           # the right way
print("grand", out(GRAND))                                 # a leaky-started process can still recover
restart.launch(["/bin/sh", "-c", "echo $QT_SCREEN_SCALE_FACTORS ${QT_ENABLE_HIGHDPI_SCALING:-unset} > '%s'" % sys.argv[2]])
time.sleep(0.6)
