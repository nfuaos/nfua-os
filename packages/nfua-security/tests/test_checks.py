"""The checks and the command line on a fake machine (tests/standins.py): every area in a good, a
mixed and a broken world, the headline, dismissed warnings, read-only calls only, the Claude
gate of --plan / --set, the JSON of --list / --summary and their exit codes. No screen.

Run through the suite only (nfua_noscreen)."""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_security import wire   # noqa: E402,F401
from nfua_common import automation, testing   # noqa: E402

testing.require_harness()
for k in automation.keys():
    del os.environ[k]

from nfua_common.testing.check import Checks   # noqa: E402
from nfua_security import checks, launch, probes, safety, settings   # noqa: E402
import standins   # noqa: E402

t = Checks("checks")
WORK = tempfile.mkdtemp(prefix="nfua-security-checks-")
REAL_HOME_FILES = {}
w = standins.World(WORK)


def world(name, **extra):
    env = w.env(name)
    env["NFUA_SECURITY_TIMEOUT"] = "2"
    env["NFUA_SECURITY_TEST"] = "1"
    env.update(extra)
    return env


def run_world(name, **extra):
    env = world(name, **extra)
    old = dict(os.environ)
    os.environ.clear()
    os.environ.update(env)
    try:
        tiles = checks.run_all(probe=probes.Probe(env))
    finally:
        os.environ.clear()
        os.environ.update(old)
    return {x["id"]: x for x in tiles}, env


def cli(args, env, stdin=None):
    p = subprocess.run([sys.executable, os.path.join(HERE, "run.py")] + args, env=env, capture_output=True,
                       text=True, timeout=60, input=stdin)
    return p.returncode, p.stdout, p.stderr


# ------------------------------------------------------------------ mixed world
mixed, env_m = run_world("mixed")
t.eq([x for x in mixed], list(checks.ORDER), "every area has a tile, in order")
t.eq(mixed["firewall"]["state"], "warn", "firewall off -> calm Recommended (warn)")
t.eq(mixed["firewall"]["tier"], "recommended", "firewall off -> recommended tier")
t.ok(mixed["firewall"]["fix"]["args"] == ["--page", "onoff"], "firewall button opens the on / off page")
t.eq(mixed["updates"]["state"], "warn", "security updates waiting -> recommended")
t.ok("14 security updates" in mixed["updates"]["status"], "updates status counts the security updates",
     mixed["updates"]["status"])
t.eq(mixed["restore"]["state"], "off", "restore points not installed -> off (not counted)")
t.eq(mixed["restore"]["fix"], None, "no button for an app that is not there")
t.eq(mixed["backup"]["state"], "warn", "no backup target -> recommended")
t.eq(mixed["encryption"]["state"], "off", "plain ext4 root -> Neutral/Optional (off)")
rows = dict(mixed["encryption"]["details"])
t.eq(rows.get("Swap file"), "Not encrypted", "swap file on the plain root is not encrypted")
t.eq(rows.get("Swap in memory (zram)"), "Never written to a drive", "zram is not a drive")
t.eq(mixed["secureboot"]["state"], "off", "Secure Boot off -> Neutral/Optional (off)")
t.eq(dict(mixed["secureboot"]["details"]).get("Security chip (TPM)"), "Not found", "no TPM")
t.eq(dict(mixed["secureboot"]["details"]).get("Kernel lockdown"), "Off", "lockdown [none] -> Off")
t.eq(mixed["account"]["state"], "off", "intentional automatic sign-in -> Neutral/Optional (off)")
t.eq(mixed["account"]["fix"]["app"], "nfua-settings", "account button opens Settings")
t.eq(mixed["account"]["fix"]["args"], ["--page", "signin"], "... at Sign-in options")
t.eq(mixed["firmware"]["state"], "warn", "a firmware update -> recommended")
t.ok("1 firmware update" in mixed["firmware"]["status"], "firmware status", mixed["firmware"]["status"])
t.eq(mixed["firmware"]["source"], "nfua-devmgr --drivers --firmware --json", "firmware read through Device Manager")
t.eq(dict(mixed["firmware"]["details"]).get("System firmware"), "1.0.2 → 1.0.4", "the device and its new version")
t.eq(mixed["firmware"]["fix"]["args"], ["--view", "drivers"], "firmware button opens Device Manager's Drivers view")
t.eq(dict(mixed["firmware"]["details"]).get("Host security level (fwupd)"), "HSI:1 of 5", "HSI level from fwupd")
t.eq(mixed["antivirus"]["state"], "off", "no scanner -> off (optional, no fake protection)")
t.ok(mixed["antivirus"]["fix"]["app"] == "nfua-install", "virus scanner button opens App Installer")
t.eq(mixed["antivirus"]["fix"]["args"], ["--page", "browse", "--package", "clamav"], "... at the ClamAV package")
t.ok("1.5.4" in json.dumps(mixed["antivirus"]["details"]), "the offer names the version App Installer has")
t.eq(mixed["mitigations"]["state"], "good", "CPU mitigations on by default -> good")
t.eq(mixed["mitigations"]["fix"]["app"], "nfua-settings", "mitigations opens Settings performance page")
t.eq(mixed["mitigations"]["fix"]["args"], ["--page", "performance"], "mitigations --page performance")
s = checks.summary(list(mixed.values()))
t.eq(s["state"], "warn", "headline: Worth a look while firewall/updates/backup/firmware are recommended")
t.eq(s["bad"], [], "no emergency red alerts in typical desktop mixed world")
calls = w.calls()
t.ok(calls, "the stand-ins were called")
bad_calls = [c for c in calls if not standins.is_read_only(c)]
t.eq(bad_calls, [], "only read-only commands were run")

# CPU mitigations off test (M-106)
with open(os.path.join(env_m["NFUA_SYSROOT"], "proc", "cmdline"), "w") as f:
    f.write("BOOT_IMAGE=/vmlinuz root=/dev/nvme0n1p2 ro mitigations=off\n")
with open(os.path.join(env_m["NFUA_SYSROOT"], "sys", "devices", "system", "cpu", "vulnerabilities", "spectre_v2"), "w") as f:
    f.write("Vulnerable\n")
mit_off = checks.run_one("mitigations", probes.Probe(env_m))
t.eq(mit_off["state"], "off", "mitigations=off -> calm informational optional state")
t.ok("max performance" in mit_off["status"].lower(), "mitigations=off status says max performance", mit_off["status"])

# ------------------------------------------------------------------ good world
good, env_g = run_world("good")
for a in checks.ORDER:
    t.eq(good[a]["state"], "good", "good world: %s is green" % a, good[a]["status"])
t.eq(checks.summary(list(good.values()))["state"], "good", "good world: protected")
t.eq(dict(good["secureboot"]["details"]).get("Security chip (TPM)"), "Found (version 2.0)", "TPM 2.0 found")
t.ok("definitions up to date" in good["antivirus"]["status"], "ClamAV fresh definitions")
t.ok(any("as they open" in k for k, v in good["antivirus"]["details"]), "says whether files are watched")
t.eq(dict(good["encryption"]["details"]).get("System drive"), "Encrypted", "root on LUKS -> encrypted")
t.eq(good["firmware"]["source"], "fwupdmgr get-updates", "an older Device Manager: fwupd itself is asked")

# ------------------------------------------------------------------ broken world
t0 = time.monotonic()
broken, env_b = run_world("broken")
took = time.monotonic() - t0
t.ok(took < 8, "a hanging app is stopped by its time limit (%.1f s)" % took)
t.eq(sorted(broken), sorted(checks.ORDER), "broken world: still a tile for every area")
t.eq(broken["firewall"]["state"], "unknown", "firewall answering garbage -> unknown")
t.eq(broken["updates"]["state"], "unknown", "updates hanging -> unknown")
t.ok("did not answer" in json.dumps(broken["updates"]["details"]), "says it did not answer")
t.eq(broken["backup"]["state"], "unknown", "broken JSON -> unknown")
t.eq(broken["account"]["state"], "off", "accounts app missing -> off")
t.eq(broken["encryption"]["state"], "unknown", "no root mount -> unknown")
t.eq(broken["secureboot"]["state"], "off", "no EFI folder -> legacy BIOS (optional)")
t.ok("Legacy BIOS" in broken["secureboot"]["status"], "says Legacy BIOS")
t.eq(broken["firmware"]["state"], "unknown", "fwupd daemon not answering -> unknown")
empty = os.path.join(WORK, "empty-bin")
os.makedirs(empty, exist_ok=True)
nofw = checks.run_one("firmware", probes.Probe(dict(env_m, PATH=empty)))
t.eq(nofw["state"], "off", "no fwupdmgr on PATH -> off")
t.ok(nofw["fix"] and nofw["fix"]["app"] == "nfua-install", "... with App Installer to get it")
t.eq(nofw["fix"]["args"], ["--page", "browse", "--package", "fwupd"], "... at the fwupd package")
for a in checks.ORDER:
    t.ok(broken[a]["state"] in checks.STATES, "broken world: %s has a known state" % a)
t.eq(checks.summary(list(broken.values()))["state"], "unknown", "broken world headline: mostly protected (unknowns only)")

# ------------------------------------------------------------------ the app icon (the user's pick)
import hashlib   # noqa: E402
from nfua_common import assets   # noqa: E402
man = assets.load(os.path.join(HERE, "assets", "slots.json"))
app_slot = man.slot("security.app")
t.eq(app_slot["origin"], "ours", "security.app: NFUA art")
t.ok((app_slot.get("source") or "").startswith("NFUA Security Shield/Carbon Neon Variants/"), "security.app: its set")
sums = {}
for line in open(os.path.join(HERE, "icons", "app", "SOURCE.txt")):
    if line.strip() and not line.startswith("#"):
        h, f, _src = line.split(None, 2)
        sums[f] = h
for z in app_slot["sizes"]:
    r = man.resolve("security.app", z)
    want = "png-full/nfua-sec-c03-gold-bezel-azure-lime_%d.png" % z
    t.ok(r.kind == "file" and r.path.endswith(want), "security.app at %d px is its own %d px picture" % (z, z), r)
    if r.kind == "file" and os.path.isfile(r.path):
        t.eq(hashlib.sha256(open(r.path, "rb").read()).hexdigest(), sums.get(want), "%d px matches SOURCE.txt" % z)
others = [s for s in man.order if s != "security.app"]
t.ok(all(not man.slot(s).get("source") and not man.slot(s).get("current") for s in others),
     "the other 15 slots keep their fallbacks (nothing picked for the user)")

# ------------------------------------------------------------------ the HSI level
t.eq(checks.hsi_level([]), 0, "HSI: nothing -> 0")
t.eq(checks.hsi_level([{"HsiLevel": 1, "Flags": ["success"]}, {"HsiLevel": 2, "Flags": ["success"]},
                       {"HsiLevel": 3, "Flags": []}]), 2, "HSI: first failing level stops it")
t.eq(checks.hsi_level([{"HsiLevel": 1, "Flags": []}, {"HsiLevel": 2, "Flags": ["success"]}]), 0,
     "HSI: a failing level 1 gives 0")

# ------------------------------------------------------------------ dismissing
tiles = [dict(x) for x in mixed.values()]
fp = checks.fingerprint(mixed["encryption"])
red_acct = dict(mixed["account"], state=checks.BAD, status="Your account has no password")
tiles_with_red = [red_acct if x["id"] == "account" else x for x in tiles]
checks.apply_dismissed(tiles_with_red, {"encryption": fp, "firewall": "*", "account": "*"})
dz = {x["id"]: x for x in tiles_with_red}
t.ok(dz["encryption"]["dismissed"], "an optional item can be dismissed")
t.ok(dz["firewall"]["dismissed"], "a recommended warning can be dismissed")
t.ok(not dz["account"]["dismissed"], "a red emergency (no password) is never dismissed")
s2 = checks.summary(tiles_with_red)
t.ok("firewall" not in s2["warn"], "a dismissed warning leaves the summary")
# dismissing all recommended items reaches 'All good ✓'
all_warn_dismissed = {x["id"]: "*" for x in tiles if x["state"] == checks.WARN}
checks.apply_dismissed(tiles, all_warn_dismissed)
s_good = checks.summary(tiles)
t.eq((s_good["state"], s_good["title"]), ("good", "All good \u2713"), "dismissing all active warnings reaches All good ✓")
changed = dict(mixed["encryption"], status="Part of the system is not encrypted (swap)")
checks.apply_dismissed([changed], {"encryption": fp})
t.ok(not changed["dismissed"], "a changed status shows again")
checks.apply_dismissed([changed], {"encryption": "*"})
t.ok(changed["dismissed"], "'*' (from --set) dismisses whatever the status says")
t.eq(settings.KEYS["dismissed"].parse("encryption,secureboot"), {"encryption": "*", "secureboot": "*"},
     "--set dismissed=a,b")
t.raises(Exception, lambda: settings.KEYS["dismissed"].parse("nonsense"), "unknown area refused")

# ------------------------------------------------------------------ the gate
t.ok(safety.gate({"CLAUDECODE": "1"}), "gate: CLAUDECODE")
t.ok(safety.gate({"CLAUDE_ANYTHING": "x"}), "gate: any CLAUDE* name")
t.ok(safety.gate({"ANTIGRAVITY_AGENT": "1"}), "gate: ANTIGRAVITY_AGENT")
t.ok(safety.gate({"AGY_SESSION": "1"}), "gate: AGY_SESSION")
t.ok(safety.gate_pid(0) and safety.gate_pid(None) and safety.gate_pid(-1), "gate_pid: invalid pid fails closed")
t.eq(safety.gate({"HOME": "/home/jdoe"}), None, "gate open without them")
for marker in ("CLAUDE_TEST_GATE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
    os.environ[marker] = "1"
    ok, why = launch.open_action({"label": "Open NFUA Firewall", "app": "nfua-firewall", "args": []},
                                 probes.Probe(env_m))
    del os.environ[marker]
    t.ok(not ok and "automation" in why, "a button from an agent session (%s) opens nothing" % marker, why)
rec = os.path.join(WORK, "opened.jsonl")
os.environ["NFUA_SECURITY_OPENED"] = rec
ok, why = launch.open_action({"label": "Open NFUA Firewall", "app": "nfua-firewall", "args": ["--page", "onoff"]},
                             probes.Probe(env_m))
t.ok(ok, "without the gate the button opens the app (recorded in the harness)", why)
got = [json.loads(x) for x in open(rec)] if os.path.exists(rec) else []
t.ok(got and got[-1]["argv"][0].endswith("/nfua-firewall") and got[-1]["argv"][1:] == ["--page", "onoff"],
     "the recorded command is the firewall's own, with its page", got)
ok, why = launch.open_action({"label": "x", "app": "nfua-nothing", "args": []}, probes.Probe(env_m))
t.ok(not ok and "not installed" in why, "an app that is not installed is not opened")
del os.environ["NFUA_SECURITY_OPENED"]

# ------------------------------------------------------------------ the command line
env = world("mixed", NFUA_SECURITY_OPENED=rec)
env["PATH"] = env["PATH"]                     # stand-ins only
rc, out, err = cli(["--list", "--json"], env)
d = json.loads(out) if out.strip().startswith("{") else {}
t.eq(rc, 1, "--list --json exits 1 when something needs a look", err)
t.eq([x["id"] for x in d.get("tiles", [])], list(checks.ORDER), "--list --json has every tile")
t.eq(d.get("summary", {}).get("state"), "warn", "--list --json summary")
rc, out, err = cli(["--summary", "--json"], world("good"))
t.eq(rc, 0, "--summary --json exits 0 when protected", err)
t.eq(json.loads(out or "{}").get("state"), "good", "--summary --json state")
rc, out, err = cli(["--list", "--json", "--area", "firewall,account"], env)
t.eq([x["id"] for x in json.loads(out or "{}").get("tiles", [])], ["firewall", "account"], "--area picks areas")
rc, out, err = cli(["--list", "--json", "--area", "nope"], env)
t.eq(rc, 2, "--area with an unknown name: usage error")
rc, out, err = cli(["--list"], env)
t.eq(rc, 2, "--list without --json: usage error")
for marker in ("CLAUDE_TEST_GATE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
    rc, out, err = cli(["--plan", "open", "firewall"], dict(env, **{marker: "1"}))
    pl = json.loads(out or "{}")
    t.eq(rc, 0, "--plan open works from %s" % marker, err)
    t.ok(pl.get("would_open") is False and "automation" in pl.get("why", ""), "--plan says the gate is shut (%s)" % marker, pl)
    t.ok(pl.get("buttons") and pl["buttons"][0]["argv"][1:] == ["--page", "onoff"], "--plan names the command", pl)
    rc, out, err = cli(["--set", "dismissed=encryption"], dict(env, **{marker: "1"}))
    t.ok(rc != 0, "--set from %s is refused" % marker, out + err)
    t.ok(not os.path.exists(os.path.join(env["HOME"], ".config", "nfua", "security", "settings.json")),
         "... and nothing was written (%s)" % marker)
rc, out, err = cli(["--plan", "open", "restore"], env)
t.eq(json.loads(out or "{}").get("buttons"), [], "--plan for an area without an app: no buttons")
rc, out, err = cli(["--set", "dismissed=encryption"], env)
t.eq(rc, 0, "--set dismissed works without the gate", out + err)
rc, out, err = cli(["--get", "dismissed"], env)
t.ok("encryption" in out, "--get dismissed", out)
rc, out, err = cli(["--summary", "--json"], env)
t.ok("encryption" not in json.loads(out or "{}").get("warn", []), "a dismissed area leaves the summary")
rc, out, err = cli(["--status"], env)
st = json.loads(out or "{}")
t.ok(st.get("running") is False and st.get("visible") is False, "--status of a closed window", out)
rc, out, err = cli(["--keys"], env)
t.ok("dismissed" in out and "theme" in out, "--keys lists the keys")
rc, out, err = cli(["--bogus"], env)
t.eq(rc, 2, "unknown argument: usage error")
rc, out, err = cli(["--page", "nowhere"], env)
t.eq(rc, 2, "unknown page: usage error")
rc, out, err = cli(["--version"], env)
t.ok(out.startswith("nfua-security "), "--version")
t.eq([c for c in w.calls() if not standins.is_read_only(c)], [], "the command line ran only read-only commands")

import shutil   # noqa: E402
if os.path.realpath(WORK).startswith(tempfile.gettempdir()):
    shutil.rmtree(WORK, ignore_errors=True)
sys.exit(t.finish())
