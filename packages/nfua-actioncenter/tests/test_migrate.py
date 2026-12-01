"""Phase 4 folders (2026-11-20): the old ~/.config/win10actioncenter and ~/.local/share/win10actioncenter
are copied once into ~/.config/nfua/actioncenter and ~/.local/share/nfua/actioncenter at start
(paths.migrate), then install.sh's folder step renames the old ones to <old>.migrated-<date> and
creates no old name (wave 2c); install again =
nothing changes; --undo puts the old folders back.  All in a FAKE home inside the test folder."""
import common
from common import check
import json
import os
import subprocess
import sys

H = os.path.join(common.TMP, "home")
CFG, DATA = os.path.join(H, ".config"), os.path.join(H, ".local", "share")
os.makedirs(os.path.join(CFG, "win10actioncenter"))
os.makedirs(os.path.join(DATA, "win10actioncenter", "img"))
json.dump({"v": 3, "toast_ms": 4000}, open(os.path.join(CFG, "win10actioncenter", "config.json"), "w"))
open(os.path.join(CFG, "win10actioncenter", "notifyrc"), "w").write("[Applications][x]\nShowPopups=false\n")
json.dump([{"uid": 1}], open(os.path.join(DATA, "win10actioncenter", "history.json"), "w"))

ENV = {k: v for k, v in os.environ.items() if not k.startswith("NFUA_AC_")}
ENV.update(HOME=H, XDG_CONFIG_HOME=CFG, XDG_DATA_HOME=DATA, XDG_CACHE_HOME=os.path.join(H, ".cache"))
PROBE = ("import sys; sys.path.insert(0, %r); import options, store; "
         "print(options.config_path()); print(store.data_dir())" % common.ROOT)


def probe():
    r = subprocess.run([sys.executable, "-c", PROBE], env=ENV, capture_output=True, text=True, timeout=20)
    return r.stdout.split(), r.stderr


out, err = probe()
newc, newd = os.path.join(CFG, "nfua", "actioncenter"), os.path.join(DATA, "nfua", "actioncenter")
check(out == [os.path.join(newc, "config.json"), newd], "new folders used", (out, err[-300:]))
check(json.load(open(os.path.join(newc, "config.json")))["toast_ms"] == 4000
      and os.path.isfile(os.path.join(newc, "notifyrc")) and os.path.isfile(os.path.join(newd, "history.json"))
      and os.path.isdir(os.path.join(newd, "img")), "config, notifyrc, history, pictures copied")
check(os.path.isfile(os.path.join(newc, ".migrated-from")) and os.path.isdir(os.path.join(CFG, "win10actioncenter")),
      "marker written, old folder untouched by the app")
json.dump({"v": 3, "toast_ms": 6000}, open(os.path.join(newc, "config.json"), "w"))
probe()
check(json.load(open(os.path.join(newc, "config.json")))["toast_ms"] == 6000, "copied once only (a later start keeps the new)")


def sh(*a):
    return subprocess.run(["bash", os.path.join(common.ROOT, "install.sh"), *a], env=ENV,
                          capture_output=True, text=True, timeout=30)


r = sh("--migrate-folders")
old = os.path.join(CFG, "win10actioncenter")
check(r.returncode == 0 and not os.path.lexists(old), "install: no old config name created (wave 2c)",
      (r.stderr, os.listdir(CFG)))
check(any(n.startswith("win10actioncenter.migrated-") for n in os.listdir(CFG))
      and any(n.startswith("win10actioncenter.migrated-") for n in os.listdir(DATA))
      and not os.path.exists(os.path.join(DATA, "win10actioncenter")), "old folders renamed, never deleted")
before = sorted(os.listdir(CFG)) + sorted(os.listdir(DATA))
r = sh("--migrate-folders")
check(r.returncode == 0 and sorted(os.listdir(CFG)) + sorted(os.listdir(DATA)) == before, "again: nothing changes")

# --undo: only the folder part here (the rest needs a desktop); the function is the same code
body = open(os.path.join(common.ROOT, "install.sh")).read()
fn = body[body.index("unmigrate_one() {"):body.index("case ")]
r = subprocess.run(["bash", "-c", 'set -eu; CFG=%s; DATA=%s; %s\nunmigrate_one "$CFG/win10actioncenter"; '
                    'unmigrate_one "$DATA/win10actioncenter"' % (CFG, DATA, fn)], env=ENV, capture_output=True, text=True)
check(r.returncode == 0 and os.path.isdir(old) and not os.path.islink(old)
      and os.path.isfile(os.path.join(DATA, "win10actioncenter", "history.json"))
      and not any(".migrated-" in n for n in os.listdir(CFG) + os.listdir(DATA)), "undo: old folders back", r.stderr)
check(not os.path.exists(os.path.expanduser("~/.config/nfua/actioncenter/.test")), "the real home untouched")
sys.exit(common.done("migrate"))
