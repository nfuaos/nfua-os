"""Components & Extras on fake NFUA modules (a test apps folder through $NFUA_APPS_DIR) and the stand-in apt
world: states, bundle expansion with `requires`, the plan (packages first, then the parts' own installers),
not-ready and missing parts, a script path that leaves its folder, running and undoing steps, the command
line, and the real catalog (its parts are consistent; the obs-vkcapture script refuses to build while it is
not pinned and never downloads then)."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402

import fixture                                     # noqa: E402

t = Checks("extras")
W = tempfile.mkdtemp(prefix="nfua-install-extras-")
fx = fixture.build(W)
fx.apply_env()
from nfua_install import aptread, extras           # noqa: E402

BIN = os.path.join(fx.home, ".local", "bin")


def inst():
    return aptread.installed()


def s_states():
    d = extras.load()
    st = {c["id"]: extras.state(c, inst()) for c in d["components"]}
    t.eq(st["overlay"][0], "not installed", "a module not installed yet")
    t.eq(st["unpinned"], ("not available", "its source is not pinned yet"), "a script that is not ready")
    t.eq(st["missing"][0], "not available", "a module that is not on this PC")
    t.eq(st["escape"][0], "not available", "a script path out of its module folder")
    order, extra = extras.expand(["streamer"])
    t.eq([c["id"] for c in order], ["overlay", "rec"], "a bundle: its components with what they require first")
    t.eq(extra, ["streamstudio"], "and its apt: parts")
    try:
        extras.expand(["nope"])
        t.ok(False, "an unknown id is refused")
    except ValueError:
        t.ok(True, "an unknown id is refused")


def s_plan_and_run():
    p = extras.plan(["streamer"], inst())
    t.eq(p["apt"], ["streamstudio", "libstream0"], "packages to install (the bundle's, then the components')")
    t.eq([os.path.basename(s["argv"][1]) for s in p["steps"]], ["install.py", "rec-build.sh"],
         "then the module installer, then the build script")
    t.ok(p["steps"][0]["argv"][0] == "/usr/bin/python3" and p["steps"][1]["argv"][0] == "/bin/bash", "interpreters named")
    lines = []
    for s in p["steps"]:
        t.eq(extras.run_step(s, on_line=lines.append), 0, "step runs: %s" % os.path.basename(s["argv"][1]))
    t.ok(os.access(os.path.join(BIN, "nfua-fakeoverlay"), os.X_OK), "the module's command exists (throwaway HOME)")
    t.ok(any("built" in l for l in lines), "the script's output is passed on", lines)
    st = {c["id"]: extras.state(c, inst()) for c in extras.load()["components"]}
    t.eq(st["overlay"][0], "installed", "module installed")
    t.eq(st["rec"], ("partly", "missing: libstream0"), "script done, package still missing: partly")
    p = extras.plan(["streamer"], inst())
    t.eq((p["apt"], p["steps"], p["already"]), (["streamstudio", "libstream0"], [], ["Fake overlay"]),
         "the plan now only has the packages")
    p = extras.plan(["unpinned", "missing"], inst())
    t.eq((p["apt"], p["steps"]), ([], []), "nothing runs for parts that are not available")
    t.eq(len(p["unavailable"]), 2, "both are named")
    b = extras.plan(["broken"], inst())["steps"][0]
    t.eq(extras.run_step(b), 4, "a failing script gives its code")
    undo = extras.undo_steps("rec")
    t.eq([u["argv"][-1] for u in undo], ["--undo"], "undo of a component: its script with --undo")
    t.eq(extras.run_step(undo[0]), 0, "undo runs")
    t.eq(extras.state(extras.components()["rec"], inst())[0], "not installed", "script part gone again")
    t.eq(extras.run_step(extras.undo_steps("overlay")[0]), 0, "module --undo")
    t.ok(not os.path.exists(os.path.join(BIN, "nfua-fakeoverlay")), "module command removed")


def s_cli():
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--extras", "--json"], capture_output=True,
                       text=True, env=fx.env(), timeout=60)
    d = json.loads(r.stdout)
    t.eq([c["id"] for c in d["components"]][:2], ["overlay", "rec"], "--extras lists components")
    t.eq(d["bundles"][0]["id"], "streamer", "and bundles")
    t.eq([(c["id"], c["about"]) for c in d["components"]][:2], [("overlay", "a test module"), ("rec", "apt + script")],
         "--extras --json: one about line per component")
    t.eq(d["bundles"][0]["about"], "bundle", "and per bundle")
    t.ok(all(set(c) >= {"id", "name", "about", "state", "detail"} for c in d["components"]), "every component row")
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--extras", "streamer", "--json"],
                       capture_output=True, text=True, env=fx.env(), timeout=60)
    t.eq(json.loads(r.stdout)["apt"], ["streamstudio", "libstream0"], "--extras ID: the plan")
    t.eq([c["args"] for c in fx.calls("apt-get") if "-s" not in c["args"]], [], "only read, nothing installed")


def s_real_catalog():
    d = extras.load(extras.FILE)
    ids = [c["id"] for c in d["components"]]
    t.ok({"voice", "gamemode", "presets", "studio", "gamecapture"} <= set(ids), "the real components", ids)
    for retired in ("overlay", "gsr", "vkcapture"):
        t.ok(retired not in ids, "retired/broken stub %s removed from extras.json" % retired, ids)
        t.ok(all(retired not in b["parts"] for b in d["bundles"]), "no bundle references %s" % retired)
    t.ok(all(not s.get("not_ready") for c in d["components"] for s in c["steps"]),
         "zero broken 'not available' stubs in extras.json")
    streamer = [b for b in d["bundles"] if b["id"] == "streamer"][0]
    t.ok("apt:obs-studio" in streamer["parts"] and "gamecapture" in streamer["parts"],
         "Streamer mode offers OBS Studio with linux-gamecapture", streamer["parts"])
    gamer = [b for b in d["bundles"] if b["id"] == "gamer"][0]
    t.ok("presets" in gamer["parts"] and "gamemode" in gamer["parts"], "Gamer has Game Mode and Performance Presets")
    t.ok(not any("proton" in p.lower() or "keep-game" in p for b in d["bundles"] for p in b["parts"]),
         "no GE-Proton and no PC-private script in the bundles")
    t.eq(sorted(b["id"] for b in d["bundles"]), ["gamer", "streamer"], "the real bundles")
    t.ok(all(x.get("about") for x in d["components"] + d["bundles"]), "every real part and bundle has an about line")
    for b in d["bundles"]:
        for p in b["parts"]:
            t.ok(p.startswith("apt:") or p in ids, "bundle part %s is known" % p)
    for c in d["components"]:
        for s in c["steps"]:
            if s["kind"] == "apt":
                t.ok(all(isinstance(x, str) and x for x in s["packages"]), "%s: package names" % c["id"])

    # M-72 / M-13: .deb-installed nfua-gamemode / nfua-presets / linux-gamecapture (no install.py folder)
    empty_apps = os.path.join(W, "empty-apps")
    os.makedirs(empty_apps, exist_ok=True)
    old_apps = os.environ.get("NFUA_APPS_DIR")
    os.environ["NFUA_APPS_DIR"] = empty_apps
    try:
        deb_inst = dict(inst(), **{
            "nfua-gamemode": fixture.pkg("0.1.0-1", "0.1.0-1", "Game Mode"),
            "nfua-presets": fixture.pkg("0.1.0-1", "0.1.0-1", "Performance Presets"),
            "linux-gamecapture": fixture.pkg("1.0.0-1", "1.0.0-1", "OBS Game Capture"),
        })
        gm_st = extras.state(extras.components(d)["gamemode"], deb_inst)
        pr_st = extras.state(extras.components(d)["presets"], deb_inst)
        gc_st = extras.state(extras.components(d)["gamecapture"], deb_inst)
        t.eq(gm_st, ("installed", ""), ".deb-installed nfua-gamemode detected via dpkg status without install.py")
        t.eq(pr_st, ("installed", ""), ".deb-installed nfua-presets detected via dpkg status without install.py")
        t.eq(gc_st, ("installed", ""), "M-13: .deb-installed linux-gamecapture detected via dpkg status")
        t.eq(extras.undo_steps("gamecapture", d, deb_inst), [],
             "M-13: .deb-installed gamecapture has no user-space undo steps")
        gc_av_st, gc_av_msg = extras.state(extras.components(d)["gamecapture"], inst())
        t.ok(gc_av_st == "not available"
             and "linux-gamecapture source is not on this PC" in gc_av_msg,
             "M-13: gamecapture reports clean --ready message when source is absent", (gc_av_st, gc_av_msg))
        p_gamer = extras.plan(["gamer"], deb_inst, d)
        t.eq(p_gamer["unavailable"], [], "Gamer bundle has no unavailable components when .deb-installed")
        t.ok("Game Mode" in p_gamer["already"] and "Performance Presets" in p_gamer["already"],
             "Gamer plan marks .deb-installed Game Mode and Performance Presets as already installed", p_gamer)
        p_streamer = extras.plan(["streamer"], deb_inst, d)
        t.eq(p_streamer["unavailable"], [], "M-13: Streamer bundle has no unavailable components")
        t.ok("OBS Game Capture" in p_streamer["already"],
             "M-13: Streamer plan marks .deb-installed OBS Game Capture as already installed", p_streamer)

        # Also detected via /usr/bin-style command on PATH even if dpkg dict didn't list it
        usr_bin = os.path.join(W, "fake-usr-bin")
        os.makedirs(usr_bin, exist_ok=True)
        for cmd_name in ("nfua-gamemode", "nfua-presets"):
            cp = os.path.join(usr_bin, cmd_name)
            with open(cp, "w") as f:
                f.write("#!/bin/sh\nexit 0\n")
            os.chmod(cp, 0o755)
        old_path = os.environ["PATH"]
        os.environ["PATH"] = usr_bin + ":" + old_path
        try:
            t.eq(extras.state(extras.components(d)["gamemode"], inst()), ("installed", ""),
                 "nfua-gamemode detected via PATH binary without install.py")
            t.eq(extras.state(extras.components(d)["presets"], inst()), ("installed", ""),
                 "nfua-presets detected via PATH binary without install.py")
        finally:
            os.environ["PATH"] = old_path
    finally:
        if old_apps is None:
            os.environ.pop("NFUA_APPS_DIR", None)
        else:
            os.environ["NFUA_APPS_DIR"] = old_apps

    script = os.path.join(REPO, "tools", "vkcapture-build.sh")
    fake = os.path.join(W, "fakegit")
    os.makedirs(fake, exist_ok=True)
    with open(os.path.join(fake, "git"), "w") as f:      # never the network in a test
        f.write('#!/bin/sh\necho "$@" >> "%s/git-calls.txt"\necho "git stand-in: no network in tests" >&2\nexit 128\n' % W)
    os.chmod(os.path.join(fake, "git"), 0o755)
    env = dict(fx.env(), PATH=fake + ":" + os.environ["PATH"].replace(fixture.STANDINS + ":", ""))
    for mode, rc, words in (("--pinned", 0, "pinned: v1.5.6"), ("--status", 1, "not installed"),
                            ("--undo", 1, "nothing to undo"), ("--frob", 1, "usage"), ("--pin", 1, "usage")):
        r = subprocess.run(["/bin/bash", script] + ([mode] if mode else []), capture_output=True, text=True, env=env,
                           timeout=30, cwd=W)
        t.ok(r.returncode == rc and words in (r.stdout + r.stderr), "vkcapture-build.sh %s: %s" % (mode, words),
             (r.returncode, r.stdout + r.stderr))
    r = subprocess.run(["/bin/bash", script, "--check"], capture_output=True, text=True, env=env, timeout=30, cwd=W)
    calls = open(os.path.join(W, "git-calls.txt")).read() if os.path.exists(os.path.join(W, "git-calls.txt")) else ""
    t.ok(r.returncode != 0 and "verified" not in r.stdout, "--check stops when the source cannot be fetched", r.stdout)
    t.ok("clone" in calls and "--branch v1.5.6" in calls and "github.com/nowrep/obs-vkcapture" in calls,
         "it asks for exactly the pinned tag from the author's repository", calls)
    t.ok(not [n for n in os.listdir(os.path.join(fx.home, ".cache"))] if os.path.isdir(os.path.join(fx.home, ".cache"))
         else True, "its work folder is removed again")
    text = open(script).read()
    import re
    t.ok(re.search(r'^COMMIT="[0-9a-f]{40}"$', text, re.M) and re.search(r'^SHA512="[0-9a-f]{128}"$', text, re.M),
         "a full commit id and sha512 are pinned")
    t.ok("commit mismatch" in text and "sha512 mismatch" in text, "the script checks commit and sha512 before building")

    # M-13: tools/gamecapture-build.sh (--status, --undo, --check)
    gc_script = os.path.join(REPO, "tools", "gamecapture-build.sh")
    gc_env = dict(fx.env(), NFUA_APPS_DIR=empty_apps)
    for mode, rc, words in (("--status", 1, "not installed"), ("--undo", 1, "nothing to undo"),
                            ("--frob", 1, "usage"), ("--check", 1, "source folder was not found")):
        r = subprocess.run(["/bin/bash", gc_script, mode], capture_output=True, text=True, env=gc_env,
                           timeout=30, cwd=W)
        t.ok(r.returncode == rc and words in (r.stdout + r.stderr), "M-13 gamecapture-build.sh %s" % mode,
             (r.returncode, r.stdout + r.stderr))
    # Fake system-wide install under NFUA_INSTALL_ROOT
    os.makedirs(os.path.join(fx.root, "usr/lib/x86_64-linux-gnu/obs-plugins"), exist_ok=True)
    os.makedirs(os.path.join(fx.root, "usr/share/vulkan/implicit_layer.d"), exist_ok=True)
    open(os.path.join(fx.root, "usr/lib/x86_64-linux-gnu/obs-plugins/linux-gamecapture.so"), "wb").write(b"\x7fELF")
    open(os.path.join(fx.root, "usr/share/vulkan/implicit_layer.d/gamecapture_64.json"), "w").write("{}")
    r = subprocess.run(["/bin/bash", gc_script, "--status"], capture_output=True, text=True, env=gc_env,
                       timeout=30, cwd=W)
    t.ok(r.returncode == 0 and "installed system-wide" in r.stdout,
         "M-13: gamecapture-build.sh --status detects system-wide install in root", (r.returncode, r.stdout))

    # M-143 / M-139: extras.step_done detects linux-gamecapture.so directly (even without dpkg entry)
    os.environ["NFUA_APPS_DIR"] = empty_apps
    try:
        t.eq(extras.state(extras.components(d)["gamecapture"], inst()), ("installed", ""),
             "M-139/M-143: extras.state detects /usr/lib/x86_64-linux-gnu/obs-plugins/linux-gamecapture.so directly")
    finally:
        if old_apps is None:
            os.environ.pop("NFUA_APPS_DIR", None)
        else:
            os.environ["NFUA_APPS_DIR"] = old_apps
        for p in (os.path.join(fx.root, "usr/lib/x86_64-linux-gnu/obs-plugins/linux-gamecapture.so"),
                  os.path.join(fx.root, "usr/share/vulkan/implicit_layer.d/gamecapture_64.json")):
            if os.path.exists(p):
                os.unlink(p)


def s_packaged_vs_dev_filtering():
    """M-143: packaged distro installs filter out dev-only module/script entries that are neither installed
    nor available via APT/Flatpak, while keeping APT-backed entries (e.g. nfua-voice, linux-gamecapture) and
    keeping all dev entries visible in dev-tree mode."""
    empty_apps = os.path.join(W, "empty-apps-m143")
    os.makedirs(empty_apps, exist_ok=True)
    old_apps = os.environ.get("NFUA_APPS_DIR")
    old_path = os.environ.get("PATH", "")
    clean_path = fixture.STANDINS + ":/usr/bin:/bin"
    os.environ["NFUA_APPS_DIR"] = empty_apps
    os.environ["PATH"] = clean_path
    try:
        # Add APT availability for nfua-voice and linux-gamecapture, leave nfua-studio dev-only
        fx.reset()
        w = fx.world()
        w["packages"]["nfua-voice"] = fixture.pkg(None, "0.2.0-1", "NFUA voice commands")
        w["packages"]["linux-gamecapture"] = fixture.pkg(None, "1.0.0-1", "OBS Game Capture")
        w["packages"]["obs-studio"] = fixture.pkg(None, "30.0-1", "OBS Studio")
        w["packages"]["steam-installer"] = fixture.pkg(None, "1.0-1", "Steam")
        w["packages"]["mangohud"] = fixture.pkg(None, "0.7-1", "MangoHud")
        w["packages"]["gamemode"] = fixture.pkg(None, "1.8-1", "GameMode")
        w["packages"]["nfua-gamemode"] = fixture.pkg("0.2.0-1", "0.2.0-1", "NFUA Game Mode")
        fx._write(w)

        # Dev tree (packaged=False) keeps everything including unavailable dev-only studio & presets
        dev_data = extras.load(extras.FILE, packaged=False)
        dev_ids = [c["id"] for c in dev_data["components"]]
        t.ok({"voice", "gamemode", "presets", "studio", "gamecapture"} <= set(dev_ids),
             "M-143: dev-tree mode keeps all components", dev_ids)

        # Packaged mode (packaged=True): keeps installed (gamemode) + APT-backed (voice, gamecapture),
        # filters out dev-only unavailable entries (studio, presets), and prunes missing parts from bundles
        pkg_data = extras.load(extras.FILE, packaged=True)
        pkg_ids = [c["id"] for c in pkg_data["components"]]
        t.eq(sorted(pkg_ids), ["gamecapture", "gamemode", "voice"],
             "M-143: packaged mode filters dev-only studio/presets while keeping APT-backed voice/gamecapture and installed gamemode",
             pkg_ids)
        gamer = [b for b in pkg_data["bundles"] if b["id"] == "gamer"][0]
        t.ok("presets" not in gamer["parts"] and "gamemode" in gamer["parts"],
             "M-143: bundle parts strip filtered-out dev-only component", gamer["parts"])
        streamer = [b for b in pkg_data["bundles"] if b["id"] == "streamer"][0]
        t.eq(streamer["parts"], ["apt:obs-studio", "gamecapture"],
             "M-143: Streamer bundle keeps OBS Studio and APT-backed linux-gamecapture", streamer["parts"])

        # APT-backed components show as 'not installed' and plan installs their APT package
        cur_inst = aptread.installed()
        voice_c = extras.components(pkg_data)["voice"]
        gc_c = extras.components(pkg_data)["gamecapture"]
        t.eq(extras.state(voice_c, cur_inst), ("not installed", ""),
             "M-143: APT-backed nfua-voice is 'not installed' on packaged install")
        t.eq(extras.state(gc_c, cur_inst), ("not installed", ""),
             "M-143: APT-backed linux-gamecapture is 'not installed' on packaged install")
        p_plan = extras.plan(["voice", "streamer"], cur_inst, pkg_data)
        t.eq(p_plan["unavailable"], [], "M-143: no unavailable errors for APT-backed voice/gamecapture", p_plan)
        t.eq(p_plan["apt"], ["obs-studio", "nfua-voice", "linux-gamecapture"],
             "M-143: plan schedules APT packages for obs-studio, nfua-voice, linux-gamecapture", p_plan)

        # Env override NFUA_INSTALL_PACKAGED=1 also drives extras.load() and --extras --json
        r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--extras", "--json"],
                           capture_output=True, text=True,
                           env=fx.env(NFUA_INSTALL_EXTRAS=extras.FILE, NFUA_INSTALL_PACKAGED="1",
                                      NFUA_APPS_DIR=empty_apps, PATH=clean_path), timeout=60)
        cli_ids = sorted(c["id"] for c in json.loads(r.stdout)["components"])
        t.eq(cli_ids, ["gamecapture", "gamemode", "voice"],
             "M-143: --extras --json applies packaged filtering under NFUA_INSTALL_PACKAGED=1", cli_ids)
    finally:
        fx.reset()
        os.environ["PATH"] = old_path
        if old_apps is None:
            os.environ.pop("NFUA_APPS_DIR", None)
        else:
            os.environ["NFUA_APPS_DIR"] = old_apps

for name, fn in list(globals().items()):
    if name.startswith("s_"):
        t.section(fn, name)
fixture.remove(W)
sys.exit(t.finish())
