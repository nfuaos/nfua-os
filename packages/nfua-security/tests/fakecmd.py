# nfua-harness: exempt (a stand-in command started by the checks under test; writes only its call log in $SEC_FAKE)
"""Stand-in for one command (its name = the file name it was called by): answers from
$SEC_FAKE/<name>.json and logs the call to $SEC_FAKE/calls.log. See tests/standins.py."""
import json
import os
import sys
import time

name = os.path.basename(sys.argv[1])
args = sys.argv[2:]
fake = os.environ.get("SEC_FAKE") or ""
if not fake or not os.path.isdir(fake):
    sys.stderr.write("stand-in %s: no $SEC_FAKE\n" % name)
    sys.exit(97)
with open(os.path.join(fake, "calls.log"), "a") as f:
    f.write(json.dumps([name] + args) + "\n")
try:
    with open(os.path.join(fake, name + ".json")) as f:
        spec = json.load(f)
except (OSError, ValueError):
    spec = {}
key = " ".join(args)
ans = spec.get(key)
if ans is None:
    for k in sorted(spec, key=len, reverse=True):          # longest matching start of the arguments
        if k != "*" and (key == k or key.startswith(k + " ")):
            ans = spec[k]
            break
if ans is None:
    ans = spec.get("*", {"rc": 64, "err": "stand-in %s: no answer for %r" % (name, key)})
if ans.get("sleep"):
    time.sleep(float(ans["sleep"]))
out = ans.get("out", "")
sys.stdout.write(out if isinstance(out, str) else json.dumps(out))
sys.stderr.write(ans.get("err", ""))
sys.exit(int(ans.get("rc", 0)))
