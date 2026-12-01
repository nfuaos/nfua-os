#!/usr/bin/env python3
"""Wave B2 (2026-11-27), no screen, stand-ins only (run by tests/all.sh):

  M-40  Apps > App options > Notepad's Font row names the family the ui font role gives here (nfua_common.fonts),
        never a family written in the code; no "Arial" literal in Settings' code at all
  GPU   Display > Graphics (the power limit block) exists only while NVIDIA's own driver drives a card (stand-in GPU
        trees: nvidia shows it, amd / intel / none leave it out)
  X2    no text of one computer on any page: no HDMI black-screen hotkey, no refresh rate of one monitor, no file of
        one X configuration, no vendor's sync brand in what the pages show; the variable refresh block only where
        the `gsync` command exists
  X1    no code that runs on a click changes the system through `sudo`: the only sudo calls are the read-only
        probes (smartctl, dmidecode) and the installer; the Language page says how it really asks (locale1)

Never the real tools, screen, driver or font files: HOME / XDG folders and every tool are this test's own.
"""
import glob
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
assert os.environ.get("NFUA_HARNESS"), "run through tests/all.sh"
T = tempfile.mkdtemp(prefix="nfua-settings-waveb2-")
W = os.path.join(T, "w")
os.makedirs(os.path.join(W, "bin"))
CALLS = os.path.join(W, "calls.log")
os.environ.update(W=W, NFUA_SETTINGS_CALLS=CALLS, HOME=os.path.join(W, "home"),
                  XDG_CONFIG_HOME=os.path.join(W, "home", ".config"), XDG_DATA_HOME=os.path.join(W, "home", ".local", "share"),
                  XDG_RUNTIME_DIR=os.path.join(T, "run"),
                  PATH=os.path.join(W, "bin") + ":" + os.environ.get("PATH", ""))
os.makedirs(os.environ["XDG_RUNTIME_DIR"], mode=0o700)
for k in ("DISPLAY", "WAYLAND_DISPLAY", "NFUA_SHELL_FONT_ROLES_FILE"):
    os.environ.pop(k, None)
os.makedirs(os.environ["XDG_CONFIG_HOME"])
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (the library on sys.path)
from nfua_common.testing import gpu as fakegpu  # noqa: E402
import fixtures  # noqa: E402

fails = checks = 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def code_files():
    return sorted(glob.glob(os.path.join(ROOT, "*.py")) + glob.glob(os.path.join(ROOT, "pages", "*.py"))
                  + glob.glob(os.path.join(ROOT, "service", "*.py")))


def shown_texts(items):
    """What a page shows of its rows: labels, descriptions, notes, choices (not the technical lines)."""
    out = []
    for it in items:
        out += [getattr(it, "label", "") or "", getattr(it, "desc", "") or ""]
        for opt in getattr(it, "options", None) or []:
            if isinstance(opt, (tuple, list)) and len(opt) > 1:
                out.append(str(opt[1]))
    return [t for t in out if isinstance(t, str) and t]


try:
    # ================================================================ M-40: the Notepad font row
    import look  # noqa: E402
    from nfua_common import fonts  # noqa: E402
    from pages import apps  # noqa: E402

    def font_row():
        look._FONTS.clear()
        return next((it for it in apps.app_options() if getattr(it, "label", "") == "Font"), None)
    row = font_row()
    check("Notepad's Font row names the ui role's family here", row is not None and
          row.desc == "A font family, or: default (%s)." % look.font("ui"), row.desc if row else "no row")
    pick = next((f for f in ("DejaVu Sans", "Liberation Sans", "Noto Sans") if fonts.installed(f)), None)
    if pick:
        roles = os.path.join(W, "font-roles.json")
        with open(roles, "w") as f:
            json.dump({"ui": pick}, f)
        os.environ["NFUA_SHELL_FONT_ROLES_FILE"] = roles
        fonts.refresh()
        row = font_row()
        check("... a family chosen for the ui role is what the row names (%s)" % pick,
              row is not None and ("default (%s)" % pick) in row.desc and "Arial" not in row.desc, row.desc if row else "")
        os.environ.pop("NFUA_SHELL_FONT_ROLES_FILE")
        fonts.refresh()
        look._FONTS.clear()
    lit = [("%s:%d" % (os.path.relpath(p, ROOT), n)) for p in code_files()
           for n, line in enumerate(open(p, encoding="utf-8"), 1) if re.search(r"\bArial\b", line)]
    check("no \"Arial\" written anywhere in Settings' code (fonts by role)", not lit, str(lit))

    # ================================================================ GPU: the power limit block only with NVIDIA's driver
    from pages import system  # noqa: E402
    gpus = os.path.join(T, "gpu")
    roots = {}
    seen = {}
    for prof in ("nvidia", "amd", "intel-i915", "none", "stale-nvidiactl"):
        roots[prof] = os.environ["NFUA_GPU_ROOT"] = fakegpu.build(gpus, prof)
        keys = [getattr(it, "key", None) for it in system.display()]
        labels = [it.label for it in system.display() if it.kind == "header"]
        seen[prof] = ("gpu-power" in keys, "Graphics" in labels)
    check("Display > Graphics (power limit) shown with NVIDIA's driver", seen["nvidia"] == (True, True), str(seen))
    check("... and left out on other graphics cards / none / a stale device node (no header either)",
          all(seen[p] == (False, False) for p in ("amd", "intel-i915", "none", "stale-nvidiactl")), str(seen))
    check("no nvidia-smi was started to decide it", not [c for c in open(CALLS).read().splitlines()
                                                           if c.startswith("nvidia")] if os.path.exists(CALLS) else True)

    # ================================================================ X2: no text of one computer on the pages
    from pages import gaming  # noqa: E402
    os.environ["NFUA_GPU_ROOT"] = roots["nvidia"]
    adv = lambda: system.advanced_display()               # noqa: E731
    keys = [getattr(it, "key", None) for it in adv()]
    check("no gsync command: no variable refresh block (switch, status)", "gsync" not in keys and "gsync.status" not in keys,
          str(keys))
    check("no gsync command: no gaming.vrr toggle",
          "gaming.vrr" not in [getattr(it, "key", None) for it in gaming.latency_page()])
    fixtures.tool(os.path.join(W, "bin"), "gsync", out="G-SYNC: off   indicator: off   permission: no")
    keys = [getattr(it, "key", None) for it in adv()]
    vrr = next((it for it in adv() if getattr(it, "key", None) == "gsync"), None)
    check("with the gsync command: the switch, named in plain words", vrr is not None and "gsync.status" in keys
          and vrr.label == "Variable refresh rate", vrr.label if vrr else str(keys))
    check("with the gsync command and NVIDIA driver: gaming.vrr is shown",
          "gaming.vrr" in [getattr(it, "key", None) for it in gaming.latency_page()])
    # N-12: non-NVIDIA profiles hide NVIDIA driver toggles and ignore `gsync` even when present on PATH
    fixtures.tool(os.path.join(W, "bin"), "nvidia-settings", out="1")
    nv_keys = [getattr(it, "key", None) for it in adv()]
    check("NVIDIA with nvidia-settings: SyncToVBlank, AllowFlipping, display-nvidia shown",
          {"nv.SyncToVBlank", "nv.AllowFlipping", "display-nvidia"} <= set(nv_keys), str(nv_keys))
    for prof in ("intel-i915", "amd", "none", "stale-nvidiactl"):
        os.environ["NFUA_GPU_ROOT"] = roots[prof]
        pkeys = [getattr(it, "key", None) for it in adv()]
        gkeys = [getattr(it, "key", None) for it in gaming.latency_page()]
        check("N-12 %s: NVIDIA and unsupported VRR toggles hidden" % prof,
              not ({"nv.SyncToVBlank", "nv.AllowFlipping", "display-nvidia", "gsync", "gsync.status"} & set(pkeys))
              and "gaming.vrr" not in gkeys, str((pkeys, gkeys)))
    os.environ["NFUA_GPU_ROOT"] = roots["nvidia"]
    import pages  # noqa: E402
    banned = ("Ctrl+Alt+Home", "HDMI", "160 Hz", "20-nvidia-no-gsync", "G-SYNC", "ScrollLock", "Arial", "NVIDIA Settings")
    hits = []
    for c in pages.registry().categories:
        for p in c.pages:
            try:
                items = p.build()
            except Exception as e:                       # noqa: BLE001
                hits.append("%s: build failed %r" % (p.id, e))
                continue
            for t in shown_texts(items):
                hits += ["%s: %r" % (p.id, t[:70]) for b in banned if b in t]
            for it in items:                             # the technical lines too: no file of one computer
                for t in (getattr(it, "stored", "") or "", getattr(it, "reload", "") or ""):
                    if isinstance(t, str) and ("20-nvidia-no-gsync" in t or "Ctrl+Alt+Home" in t):
                        hits.append("%s (technical): %r" % (p.id, t[:70]))
    check("no page shows a hotkey, display, refresh rate, file or brand of one computer", not hits, str(hits[:6]))
    import display  # noqa: E402
    import displaypage  # noqa: E402  (Qt classes are only defined, no window)
    msgs = [display.BLACK_FIX, displaypage.MODE_NOTE, displaypage.MODE_STORED, displaypage.NO_LAG] + \
        [r[1] for r in displaypage.ROWS] + display.warnings({"compositor": False, "gsync": {"on": True}, "outputs": [
            {"current": None}], "nv": {"CurrentMetaMode": "x"}})
    bad = [m for m in msgs for b in banned if b in m]
    check("the display texts (black screen, mode note, warnings, readout rows) are generic", not bad, str(bad[:4]))

    # ================================================================ X1: no sudo for a change from the window
    allowed = {"install.py", "storage.py", "sysinfo.py", "store.py"}    # installer; read-only smartctl / dmidecode
    found = []
    for p in code_files():
        name = os.path.basename(p)
        for n, line in enumerate(open(p, encoding="utf-8"), 1):
            code = line.split("#", 1)[0]
            if re.search(r"""["'](sudo|pkexec)["']""", code) and name not in allowed:     # a sudo / pkexec argv
                found.append("%s:%d" % (os.path.relpath(p, ROOT), n))
    check("sudo / pkexec only in the installer and the read-only probes (smartctl, dmidecode)", not found, str(found))
    for p in ("storage.py", "sysinfo.py"):
        text = open(os.path.join(ROOT, p), encoding="utf-8").read()
        check("%s: its sudo call is a read-only probe (smartctl / dmidecode)" % p,
              ("smartctl" in text if p == "storage.py" else "dmidecode" in text))
    lp = open(os.path.join(ROOT, "languagepage.py"), encoding="utf-8").read()
    check("the Language page says it asks systemd-localed (polkit), not sudo", "sudo" not in lp and "locale1" in lp)
    import region  # noqa: E402
    src = open(os.path.join(ROOT, "region.py"), encoding="utf-8").read()
    check("... and its system change really is locale1 SetLocale with interactive authorization",
          '"SetLocale", "(asb)"' in src and "subprocess" not in src.split("def _apply", 1)[1].split("\ndef ", 1)[0])
    import keyboard  # noqa: E402
    kb = open(os.path.join(ROOT, "keyboard.py"), encoding="utf-8").read()
    check("the keyboard's system default is localectl without sudo (locale1, polkit asks) behind the change gate",
          '"localectl", "--no-convert", "set-x11-keymap"' in kb and "sysdbus.gate()" in kb and '"sudo"' not in kb)
finally:
    shutil.rmtree(T, ignore_errors=True)

print("waveb2: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.exit(1 if fails else 0)
