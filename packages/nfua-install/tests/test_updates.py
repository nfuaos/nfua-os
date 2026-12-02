"""The update engine's command line (`--updates`), the way Settings drives it: JSON progress lines, Check now,
the list by channel, install (all, named, --only), the plan / confirm step for red lines, refusals (Claude
session, polkit no / dismissed, no helper), cancel by SIGTERM while downloading, hooks, history, apt's
history.log. The helper is the stand-in on a private bus; apt is the stand-in on a fake world.
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402

import busfix                                      # noqa: E402
import fixture                                     # noqa: E402
from nfua_install import updates                   # noqa: E402

t = Checks("updates")
W = tempfile.mkdtemp(prefix="nfua-install-upd-")
fx = fixture.build(W)
fx.apply_env()
bus = busfix.start(fx)
ENV = fx.env(NFUA_INSTALL_BUS_ADDRESS=bus.address, NFUA_INSTALL_DEV_INSTALL="0")   # an installed system
KEYS = {"phase", "package", "percent", "message", "overall"}


def run(*args, **env):
    e = dict(ENV)
    e.update(env)
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--updates"] + list(args),
                       capture_output=True, text=True, env=e, timeout=120)
    return r.returncode, r.stdout, r.stderr


def lines(out):
    rows = []
    for x in out.splitlines():
        try:
            rows.append(json.loads(x))
        except ValueError:
            rows.append({"_bad": x})
    return rows


def prog(*args, **env):
    rc, out, err = run(*(list(args) + ["--json-progress"]), **env)
    return rc, lines(out), err


def well_formed(rows, what):
    t.ok(rows and all(isinstance(r, dict) and KEYS <= set(r) for r in rows), "%s: every line is JSON with phase, "
         "package, percent, message, overall" % what, [r for r in rows if not KEYS <= set(r)][:3])
    t.ok(rows and rows[-1]["phase"] in ("done", "error", "confirm"), "%s: the last line ends the job" % what,
         rows[-1:] if rows else rows)


def s_units():
    t.eq(updates.package_of("Preparing to configure libfoo1:amd64 (amd64)"), "libfoo1", "package from a status text")
    t.eq(updates.package_of("Unpacking libgtk-4-1:amd64 (4.22.4+ds-0ubuntu0.2) over (4.22.4+ds-0ubuntu0.1) ..."),
         "libgtk-4-1", "package from apt's Unpacking line")
    t.eq(updates.package_of("Get:12 http://archive.ubuntu.com/ubuntu resolute-updates/main amd64 libfwupd3 amd64 "
                            "2.1.6-3ubuntu4~26.04.1 [150 kB]"), "libfwupd3", "package from a real Get: line")
    t.eq(updates.package_of("Get:1 http://archive.example.invalid/standin libfoo1 amd64 1.1-1 [120000 B]"),
         "libfoo1", "package from the stand-in's Get: line")
    t.eq(updates.package_of("Retrieving file 3 of 10"), "", "no package in a plain progress text")
    t.eq(updates.channel_of({"origin": "NFUA OS:1/stable"}), "nfua", "NFUA OS origin -> nfua")
    t.eq(updates.channel_of({"origin": "Ubuntu:26.04/resolute-updates, NFUA OS:1/stable"}), "nfua",
         "NFUA OS anywhere in the origins -> nfua")
    t.eq(updates.channel_of({"origin": "Ubuntu:26.04/resolute-security"}), "ubuntu", "Ubuntu origin -> ubuntu")
    import io
    buf = io.StringIO()
    o = updates.Out(True, buf)
    o("download", "x", 50, "half")
    d = json.loads(buf.getvalue())
    lo, hi = updates.SPAN["download"]
    t.eq(d["overall"], lo + (hi - lo) / 2, "overall percent maps the phase into its span")


def s_list():
    fx.reset()
    w = fx.world()
    w["packages"]["nfua-shell"] = fixture.pkg("1.0-1", "1.1-1", "the NFUA OS shell", origin="NFUA OS:1/stable")
    fx._write(w)
    rc, out, err = run("list", "--json")
    d = json.loads(out)
    t.eq(rc, 0, "list --json")
    t.eq([s["id"] for s in d["sections"]], ["nfua", "ubuntu"], "two sections: NFUA OS, Ubuntu")
    t.eq([r["name"] for r in d["sections"][0]["updates"]], ["nfua-shell"], "the NFUA OS section: origin NFUA OS")
    t.eq(sorted(r["name"] for r in d["sections"][1]["updates"]), ["barview", "foo-tools", "libbar-extra", "libfoo1"],
         "the Ubuntu section: the rest (a new package an update needs too)")
    t.eq((d["counts"]["total"], d["counts"]["security"], d["counts"]["nfua"]), (5, 1, 1), "counts")
    t.ok(d["held"] == ["heldpkg"] and "phasedpkg" in d["phased"], "held and phased named")
    no_bus = "unix:path=%s/no-bus" % W
    d_off = json.loads(run("list", "--json", NFUA_INSTALL_BUS_ADDRESS=no_bus)[1])
    t.eq(d_off["helper"]["installed"], False, "no helper in the fake root (offline): said so")
    d_live = json.loads(run("list", "--json")[1])
    t.eq((d_live["helper"]["installed"], d_live["helper"]["version"]), (True, "1.3"),
         "P1-4: live GetInfo() reports active helper even before disk copy")
    t.ok(d_live["last_checked"] > 0 and d_live["read_only"] is False, "last checked; not read-only")
    os.makedirs(os.path.join(fx.root, "usr/local/libexec/nfua-install"), exist_ok=True)
    with open(os.path.join(fx.root, "usr/local/libexec/nfua-install/nfua-install-helper"), "w") as f:
        f.write('"""x"""\nVERSION = "1.0"\n')
    d = json.loads(run("list", "--json", NFUA_INSTALL_BUS_ADDRESS=no_bus)[1])
    t.eq((d["helper"]["version"], d["helper"]["can"]["install"], d["helper"]["can"]["undo"]), ("1.0", True, False),
         "helper 1.0 read from its file when offline: can install, cannot undo yet")
    d_live2 = json.loads(run("list", "--json")[1])
    t.eq(d_live2["helper"]["version"], "1.3",
         "P1-4: live GetInfo() still takes precedence over stale disk file")
    rc, out, err = run("list")
    t.ok(rc == 0 and "NFUA OS:" in out and "Ubuntu:" in out and "5 update(s) waiting, 1 security" in out,
         "list as text", out)
    t.eq([c for c in fx.calls("apt-get") if "-s" not in c["args"]], [], "list only simulated")
    t.eq(bus.polkit_calls(), [], "list asked polkit nothing")
    fx.reset()


def s_check():
    fx.reset(pending={"oldlib": "0.6-1"})
    n = len(bus.polkit_calls())
    rc, rows, err = prog("check")
    well_formed(rows, "check")
    t.eq(rc, 0, "check: exit 0", rows[-1:])
    t.ok(any(r["phase"] == "download" for r in rows), "check shows the download phase")
    t.eq(bus.polkit_calls()[n:][0]["action"], "io.github.nfuaos.install.refresh", "check asks the refresh action")
    st = rows[-1].get("state") or {}
    t.ok(any(r["name"] == "oldlib" for r in st.get("updates", [])), "the new list comes with the end of check",
         st.get("updates"))
    t.ok(rows[-1]["overall"] == 100, "check ends at 100 %")
    fx.reset()


def s_install_all():
    fx.reset(patches="overwritten", slow=0.2)          # a download that takes a moment, like a real one
    rc, rows, err = prog("install")
    well_formed(rows, "install")
    t.eq(rc, 0, "install (everything): exit 0", rows[-3:])
    p = fx.pkgs()
    t.eq((p["libfoo1"]["installed"], p["barview"]["installed"], p["libbar-extra"]["installed"]),
         ("1.1-1", "2.1-1", "2.1-1"), "updated (and the new package barview needs)")
    t.eq((p["heldpkg"]["installed"], p["phasedpkg"]["installed"]), ("5.0-1", "1.0-1"), "held and phased stay")
    ph = [r["phase"] for r in rows]
    t.ok(ph.index("plan") < ph.index("authorize") < ph.index("install") < ph.index("hooks") < ph.index("done"),
         "phases in order: plan, authorize, download/install, hooks, done", ph)
    inst = {r["package"] for r in rows if r["phase"] == "install" and r["package"]}
    t.ok({"libfoo1", "barview", "libbar-extra"} <= inst, "the install lines name each package", inst)
    dl = {r["package"] for r in rows if r["phase"] == "download" and r["package"]}
    t.ok({"libfoo1", "barview"} <= dl, "the download lines name packages", dl)
    ov = [r["overall"] for r in rows if r["phase"] not in ("confirm",)]
    t.ok(all(b >= a for a, b in zip(ov, ov[1:])), "overall percent never goes back", ov)
    plan = [r for r in rows if r["phase"] == "plan" and r.get("plan")][0]["plan"]
    t.eq(sorted(e["name"] for e in plan["upgrade"]), ["barview", "foo-tools", "libfoo1"], "the plan line lists them")
    end = rows[-1]
    t.ok(end["ok"] and end["fix_patches"] and any(h["name"] == "check-patches" for h in end["hooks"]),
         "hooks ran; check-patches found an overwritten patch -> fix_patches", end)
    t.ok(any(r["phase"] == "hooks" and r.get("hook") == "check-patches" for r in rows), "a hooks line per hook")
    real = [c["args"] for c in fx.calls("apt-get") if "-s" not in c["args"]]
    t.ok(real and "upgrade" in real[-1] and "--with-new-pkgs" in real[-1] and "--no-remove" in real[-1],
         "the real run: upgrade --with-new-pkgs --no-remove", real[-1:])
    lab = [c for c in fx.calls("apt-get") if "-s" not in c["args"]][-1]["restore"]
    t.eq(lab, {"NFUA_RESTORE_DESCRIPTION": "Update: barview, foo-tools, libfoo1, libbar-extra",
               "NFUA_RESTORE_TYPE": "Update"}, "the restore point's label (nfua-restore's apt hook)")
    rc, out, err = run("history", "--json")
    h = json.loads(out)
    t.ok(h["jobs"] and h["jobs"][0]["op"] == "update-all" and h["jobs"][0]["source"] == "updates",
         "the job is in App Installer's history", h["jobs"][:1])
    fx.reset()


def s_named_and_only():
    fx.reset()
    rc, rows, err = prog("install", "foo-tools")
    t.eq(rc, 0, "install NAME", rows[-1:])
    t.eq((fx.pkgs()["foo-tools"]["installed"], fx.pkgs()["libfoo1"]["installed"]), ("1.1-1", "1.0-1"),
         "only the named package")
    rc, rows, err = prog("install", "--only", "security")
    t.eq(rc, 0, "--only security", rows[-1:])
    t.eq((fx.pkgs()["libfoo1"]["installed"], fx.pkgs()["barview"]["installed"]), ("1.1-1", "2.0-1"),
         "--only security: the security update only")
    rc, rows, err = prog("install", "--only", "nfua")
    t.ok(rc == 0 and rows[-1].get("nothing"), "--only nfua with no NFUA OS updates: nothing to do", rows[-1:])
    rc, rows, err = prog("install", "--only", "bogus")
    t.eq(rc, 2, "--only bogus: usage")
    rc, rows, err = prog("install", "Bad Name")
    t.eq(rc, 2, "a bad name: usage")
    fx.reset()


def s_confirm():
    fx.reset()
    w = fx.world()
    w["packages"]["barview"]["new_conflicts"] = ["editor-classic"]
    fx._write(w)
    n = len(bus.polkit_calls())
    rc, rows, err = prog("install")
    t.eq(rc, 3, "a removal nobody accepted: exit 3 (confirm)", rows[-1:])
    end = rows[-1]
    t.ok(end["phase"] == "confirm" and end["red"] == [["remove", "editor-classic", "1.0-1"]] and
         end["unaccepted"]["remove"] == ["editor-classic"], "the confirm line carries the red lines", end)
    t.eq(len(bus.polkit_calls()), n, "nothing asked, nothing ran before the confirm")
    t.eq(fx.pkgs()["editor-classic"]["installed"], "1.0-1", "nothing removed")
    rc, rows, err = prog("install", "--plan")
    t.ok(rc == 0 and rows[-1]["plan"]["red"], "--plan: the plan with its red lines, exit 0")
    rc, rows, err = prog("install", "--accept-remove", "editor-classic")
    t.eq(rc, 0, "accepted with --accept-remove: runs", rows[-1:])
    t.eq(fx.pkgs()["editor-classic"]["installed"], None, "the accepted removal happened")
    fx.reset()


def s_refusals():
    fx.reset()
    n = len(bus.polkit_calls())
    rc, rows, err = prog("install", CLAUDE_CODE="1")
    t.ok(rc == 4 and rows[-1]["kind"] == "AutomationSession", "an automation session: refused before the helper", rows[-1:])
    rc, rows, err = prog("check", CLAUDE_X="1")
    t.ok(rc == 4 and rows[-1]["kind"] == "AutomationSession", "check from an automation session: refused")
    t.eq(len(bus.polkit_calls()), n, "polkit never asked for a Claude session")
    rc, rows, err = prog("install", "--plan", CLAUDE_X="1")
    t.eq(rc, 0, "--plan works from a Claude session (read only)")
    bus.polkit(change="no")
    rc, rows, err = prog("install")
    t.ok(rc == 4 and rows[-1]["kind"] == "NotAuthorized", "polkit no: exit 4 NotAuthorized", rows[-1:])
    bus.polkit(change="dismissed")
    rc, rows, err = prog("install")
    t.ok(rc == 4 and rows[-1]["kind"] == "Dismissed", "password prompt closed: exit 4 Dismissed", rows[-1:])
    bus.polkit()
    t.eq(fx.pkgs()["libfoo1"]["installed"], "1.0-1", "nothing changed by refused jobs")
    rc, rows, err = prog("install", NFUA_INSTALL_BUS_ADDRESS="unix:path=%s/no-bus" % W)
    t.ok(rc == 4 and rows[-1]["kind"] in ("NotInstalled", "Failed"), "no helper: exit 4", rows[-1:])
    rc, out, err = run("frobnicate")
    t.eq(rc, 2, "unknown action: usage")


def s_cancel():
    fx.reset(slow=1)
    e = dict(ENV)
    p = subprocess.Popen([sys.executable, os.path.join(REPO, "run.py"), "--updates", "install", "--json-progress"],
                         stdout=subprocess.PIPE, text=True, env=e)
    rows = []
    sent = False
    deadline = time.time() + 60
    for line in p.stdout:
        rows.append(json.loads(line))
        if not sent and rows[-1]["phase"] == "download":
            p.send_signal(signal.SIGTERM)
            sent = True
        if time.time() > deadline:
            break
    rc = p.wait(60)
    t.ok(sent, "a download line came")
    t.ok(rc == 1 and rows[-1]["kind"] == "Cancelled", "SIGTERM while downloading: stopped (exit 1, Cancelled)",
         rows[-2:])
    t.ok(any(r.get("cancel") is True for r in rows), "a line says it is stopping")
    t.eq(fx.pkgs()["libfoo1"]["installed"], "1.0-1", "nothing installed")
    t.ok(not any(r["phase"] == "hooks" for r in rows), "no hooks when nothing changed")
    fx.reset()


def s_step():
    """Helper 1.1's Step signal names the package even when apt's status line says name:arch."""
    from nfua_install import client
    fx.reset()
    steps, prog_ = [], []
    res = client.Client(bus.address).run({"op": "update", "packages": ["libfoo1"], "accept": {"remove": [], "downgrade": []}},
                                         on_progress=lambda *a: prog_.append(a), on_step=lambda *a: steps.append(a))
    t.ok(res["ok"], "a job with Step signals")
    t.ok(("install", "libfoo1") in [(s_[0], s_[1]) for s_ in steps], "Step: install libfoo1 (from libfoo1:amd64)", steps)
    t.ok(all(p_[1] > 0 for p_ in prog_ if p_[0] == "install"), "Progress: the percent is read past the name:arch "
         "field", prog_)
    fx.reset()


def s_apt_history():
    p = os.path.join(fx.root, "var/log/apt")
    os.makedirs(p, exist_ok=True)
    with open(os.path.join(p, "history.log"), "w") as f:
        f.write("\nStart-Date: 2026-11-18  10:00:01\nCommandline: apt-get install hello\nRequested-By: someone (1000)\n"
                "Install: hello:amd64 (2.10-3)\nEnd-Date: 2026-11-18  10:00:03\n\n"
                "Start-Date: 2026-11-19  09:00:00\nCommandline: apt-get upgrade --with-new-pkgs\n"
                "Upgrade: libfoo1:amd64 (1.0-1, 1.1-1), foo-tools:amd64 (1.0-1, 1.1-1)\n"
                "Install: libbar-extra:amd64 (2.1-1, automatic)\nEnd-Date: 2026-11-19  09:00:05\n")
    h = updates.apt_history()
    t.eq(len(h), 2, "two apt history entries")
    t.eq(h[0]["upgrade"], [{"name": "libfoo1", "from": "1.0-1", "to": "1.1-1"},
                           {"name": "foo-tools", "from": "1.0-1", "to": "1.1-1"}], "newest first, upgrades from -> to")
    t.eq(h[0]["install"], [{"name": "libbar-extra", "from": None, "to": "2.1-1"}], "automatic is not a version")
    t.eq(h[1]["command"], "apt-get install hello", "command line kept")
    rc, out, err = run("history")
    t.ok(rc == 0 and "apt 2026-11-19" in out, "history as text", out)


def s_full_upgrade_and_notify():
    # Guarded full-upgrade via --updates install --full-upgrade
    w = fx.world()
    w["packages"]["mediaplayer"]["candidate"] = "5.0-1"
    w["packages"]["mediaplayer"]["needs_full_upgrade"] = True
    w["packages"]["mediaplayer"]["new_conflicts"] = ["oldlib"]
    fx._write(w)

    # --plan shows plan cleanly; without --accept-remove it stops with exit 3 confirm
    rc_p, out_p, _ = run("install", "--full-upgrade", "--plan", "--json-progress")
    rows_p = lines(out_p)
    t.eq((rc_p, rows_p[-1]["phase"]), (0, "done"), "--updates install --full-upgrade --plan succeeds", rows_p[-1:])
    t.eq(rows_p[-1]["plan"]["remove"][0]["name"], "oldlib", "--full-upgrade --plan lists oldlib removal")
    rc, out, err = run("install", "--full-upgrade", "--json-progress")
    rows = lines(out)
    t.eq((rc, rows[-1]["phase"]), (3, "confirm"), "--updates install --full-upgrade stops with confirm when removing", rows[-1:])
    t.eq(rows[-1]["unaccepted"]["remove"], ["oldlib"], "--full-upgrade confirm names oldlib removal")
    t.eq(fx.pkgs()["mediaplayer"]["installed"], "4.0-1", "confirm stop changed nothing")

    # --accept-remove oldlib executes guarded full-upgrade
    rc, out, err = run("install", "--full-upgrade", "--accept-remove", "oldlib", "--json-progress")
    rows = lines(out)
    t.eq((rc, rows[-1]["phase"]), (0, "done"), "--updates install --full-upgrade --accept-remove succeeds", rows[-1:])
    t.eq(fx.pkgs()["mediaplayer"]["installed"], "5.0-1", "--full-upgrade upgraded mediaplayer")
    t.eq(fx.pkgs()["oldlib"]["installed"], None, "--full-upgrade removed accepted oldlib")
    fx.reset()

    # I-1: optional daily update-available notification (strictly off by default & gated in automation/test sessions)
    rc, out, err = run("notify", "--json")
    nst = json.loads(out)
    t.eq((rc, nst["enabled"], nst["interval_hours"]), (0, False, 24), "I-1: daily notify disabled by default", nst)

    # CLI --on/--check gated in automation session
    rc, out, err = run("notify", "--on", "--json-progress", CLAUDECODE="1")
    t.eq((rc, lines(out)[-1]["kind"]), (4, "AutomationSession"), "I-1: notify --on refused in automation session")
    rc, out, err = run("notify", "--check", "--json-progress")
    t.eq((rc, lines(out)[-1]["kind"]), (4, "AutomationSession"), "I-1: notify --check refused in test harness without callback")

    # Enable via CLI in user session, test daily_notify_check callback behavior (security title, 24h cooldown, disabled off)
    rc, out, err = run("notify", "--on", "--json")
    t.eq((rc, json.loads(out)["enabled"]), (0, True), "I-1: notify --on turns daily notice on")

    sent = []
    res1 = updates.daily_notify_check(notify=lambda title, body: sent.append((title, body)) or True, now=100000.0)
    t.ok(res1["ran"] and res1["notified"] and len(sent) == 1, "I-1: notifies when enabled and updates wait", res1)
    t.eq(sent[0][0], "Security updates are available", "I-1: prioritizes security updates in notice title", sent)

    # Second check within 24h with same counts -> skipped by cooldown
    res2 = updates.daily_notify_check(notify=lambda title, body: sent.append((title, body)) or True, now=103600.0)
    t.ok(res2["ran"] and not res2["notified"] and res2["reason"] == "cooldown" and len(sent) == 1,
         "I-1: 24h cooldown suppresses duplicate notice", res2)

    # After 24h -> notifies again
    res3 = updates.daily_notify_check(notify=lambda title, body: sent.append((title, body)) or True, now=200000.0)
    t.ok(res3["ran"] and res3["notified"] and len(sent) == 2, "I-1: notifies again after 24h", res3)

    # Disable -> does not notify
    rc, out, err = run("notify", "--off", "--json")
    t.eq((rc, json.loads(out)["enabled"]), (0, False), "I-1: notify --off disables daily notice")
    res4 = updates.daily_notify_check(notify=lambda title, body: sent.append((title, body)) or True, now=300000.0)
    t.eq((res4["ran"], len(sent)), (False, 2), "I-1: off state sends no notifications", res4)


try:
    for s in (s_units, s_list, s_check, s_install_all, s_named_and_only, s_confirm, s_refusals, s_cancel, s_step, s_apt_history, s_full_upgrade_and_notify):
        try:
            s()
        except Exception as ex:
            import traceback
            t.ok(False, "%s raised %r" % (s.__name__, ex), traceback.format_exc())
finally:
    bus.stop()
    fixture.remove(W)
sys.exit(t.finish())
