"""install.py --user in a fake HOME on stand-in sysfs trees: nothing on this PC's stand-in, the
environment.d + flags files + sign-in refresh on the older hybrid laptop, the user's own flags kept,
the render node followed when it moves, exact --undo."""
import os
import shutil

from common import check, env_for, read, run, summary, workdir
import fakesys

D = workdir("user")


def files_under(p):
    out = []
    for d, _ds, fs in os.walk(p):
        out += [os.path.relpath(os.path.join(d, f), p) for f in fs]
    return sorted(out)


# ---------------------------------------------------------------- this PC (stand-in): nothing written
d = os.path.join(D, "pc")
os.makedirs(d)
env = env_for(d, sysroot=fakesys.build(d, "this-pc"))
home = env["HOME"]
rc, out = run(["--user"], env)
check(rc == 0 and "Nothing to do" in out and "not a hybrid laptop" in out, "this PC: --user says nothing to do, and why",
      out)
check(files_under(home) == [], "this PC: --user wrote nothing in the home folder (not even a state file)",
      files_under(home))
rc, out = run(["--user", "--refresh"], env)
check(rc == 0 and files_under(home) == [], "this PC: --refresh without an install does nothing")
rc, out = run(["--user", "--browser", "org.example.Browser=example-flags.conf"], env)
check(rc == 0 and "Nothing to do" in out and files_under(home) == [],
      "this PC: --user --browser (App Installer after a browser install) writes nothing either", out)
for other in ("desktop-igpu-dgpu", "panel-no-battery"):
    # not hybrid laptops: no render-node override, no environment entry, no autostart; their desktop GPU is
    # on i915, so only the browser's video decoding features (M-16)
    d2 = os.path.join(D, other)
    os.makedirs(d2)
    e2 = env_for(d2, sysroot=fakesys.build(d2, other))
    rc, out = run(["--user"], e2)
    got = [f for f in files_under(e2["HOME"]) if not f.startswith(".config/nfua-hwsetup/")]
    text = read(os.path.join(e2["HOME"], ".config/chromium-flags.conf")) or ""
    check(rc == 0 and got == [".config/chromium-flags.conf"] and "--render-node-override" not in text
          and "--enable-features=AcceleratedVideoDecodeLinuxGL," in text,
          "%s: --user writes only the browser's video decoding features (no hybrid part)" % other, (out, got, text))

# ---------------------------------------------------------------- the older hybrid laptop
d = os.path.join(D, "laptop")
os.makedirs(d)
root = fakesys.build(d, "older-hybrid-laptop")
env = env_for(d, sysroot=root)
home = env["HOME"]
cfg = os.path.join(home, ".config")
own = "# my flags\n--ozone-platform-hint=auto\n--render-node-override=/dev/dri/renderD999\n"
os.makedirs(cfg)
with open(os.path.join(cfg, "chromium-flags.conf"), "w") as f:
    f.write(own)
rc, out = run(["--user", "--dry-run"], env)
check(rc == 0 and "dry run" in out and read(os.path.join(cfg, "chromium-flags.conf")) == own
      and files_under(home) == [".config/chromium-flags.conf"], "older laptop: --user --dry-run changes nothing", out)
rc, out = run(["--user"], env)
check(rc == 0, "older laptop: --user", out)
envd = read(os.path.join(cfg, "environment.d/60-nfua-hwsetup-igpu.conf")) or ""
check("DRI_PRIME=pci-0000_00_02_0\n" in envd, "environment.d: DRI_PRIME names the integrated GPU's PCI address", envd)
chrome = read(os.path.join(cfg, "chromium-flags.conf")) or ""
check("--ozone-platform-hint=auto" in chrome and "# my flags" in chrome, "the user's own flags stay", chrome)
check(chrome.count("--render-node-override=") == 1 and "--render-node-override=/dev/dri/renderD129" in chrome,
      "chromium-flags.conf: one render-node line, the integrated GPU's renderD129", chrome)
check(chrome.count("--enable-features=") == 1 and "--enable-features=AcceleratedVideoDecodeLinuxGL,"
      "AcceleratedVideoDecodeLinuxZeroCopyGL,AcceleratedVideoEncoder\n" in chrome,
      "chromium-flags.conf: one --enable-features line with the video decoding features (i915)", chrome)
el = read(os.path.join(cfg, "electron-flags.conf")) or ""
check(el.strip().endswith("--render-node-override=/dev/dri/renderD129") and "--enable-features" not in el,
      "electron-flags.conf written: the render node only", el)
auto = read(os.path.join(cfg, "autostart/nfua-hwsetup-igpu-refresh.desktop")) or ""
check("--user --refresh" in auto and "install.py" in auto and "NoDisplay=true" in auto, "sign-in refresh autostart", auto)
rc, out = run(["--user", "--status"], env)
check(rc == 0 and '"plan": "install"' in out and "renderD129" in out, "--user --status", out)

st = os.stat(os.path.join(cfg, "electron-flags.conf")).st_mtime_ns
rc, out = run(["--user", "--refresh"], env)
check(rc == 0 and os.stat(os.path.join(cfg, "electron-flags.conf")).st_mtime_ns == st and out.strip() == "",
      "--refresh with the same render node: nothing rewritten", out)

# the drivers load in the other order at the next start: the integrated GPU is renderD128 now
shutil.rmtree(os.path.join(d, "older-hybrid-laptop"))
fakesys.build(d, "older-hybrid-laptop", igpu_render=128, dgpu_render=129)
rc, out = run(["--user", "--refresh"], env)
chrome = read(os.path.join(cfg, "chromium-flags.conf")) or ""
check(rc == 0 and "renderD128 now" in out and "--render-node-override=/dev/dri/renderD128" in chrome
      and "renderD129" not in chrome and "--ozone-platform-hint=auto" in chrome,
      "--refresh follows the integrated GPU to its new render node, the user's lines kept", out + chrome)

rc, out = run(["--user", "--undo", "--dry-run"], env)
check(rc == 0 and os.path.exists(os.path.join(cfg, "electron-flags.conf")), "--user --undo --dry-run changes nothing")
rc, out = run(["--user", "--undo"], env)
check(rc == 0, "--user --undo", out)
check(read(os.path.join(cfg, "chromium-flags.conf")) == own, "--undo gave chromium-flags.conf its old text back")
check(not os.path.exists(os.path.join(cfg, "electron-flags.conf"))
      and not os.path.exists(os.path.join(cfg, "environment.d/60-nfua-hwsetup-igpu.conf"))
      and not os.path.exists(os.path.join(cfg, "autostart/nfua-hwsetup-igpu-refresh.desktop")),
      "--undo removed the environment entry, electron-flags.conf and the autostart", files_under(home))
rc, out = run(["--user", "--refresh"], env)
check(rc == 0 and not os.path.exists(os.path.join(cfg, "electron-flags.conf")), "--refresh after --undo does nothing")
check(read(os.path.join(d, "sudo-called")) is None, "the user part never calls sudo")

# ---------------------------------------------------------------- M-16: flags text (pure)
from nfua_hwsetup import plan, user   # noqa: E402

F = ",".join(plan.VAAPI_FEATURES)
own2 = ("# mine\n--enable-features=Foo\n--ozone-platform-hint=auto\n--enable-features=Bar,AcceleratedVideoEncoder\n"
        "--disable-features=AcceleratedVideoDecodeLinuxZeroCopyGL\n")
t1 = user.flags_text(own2, "/dev/dri/renderD129", plan.VAAPI_FEATURES)
check(t1.count("--enable-features=") == 1
      and "--enable-features=Foo,Bar,AcceleratedVideoDecodeLinuxGL,AcceleratedVideoEncoder\n" in t1,
      "the user's two --enable-features lines are merged with ours into ONE line (the browser keeps only the last)",
      t1)
check("AcceleratedVideoDecodeLinuxZeroCopyGL" not in t1.split("--disable-features=")[0]
      and "--disable-features=AcceleratedVideoDecodeLinuxZeroCopyGL" in t1,
      "a feature the user turned off with --disable-features is not switched on", t1)
check("--ozone-platform-hint=auto" in t1 and t1.startswith("# mine\n") and t1.rstrip().endswith(
      "--render-node-override=/dev/dri/renderD129"), "the user's other lines stay; our block at the end", t1)
check(user.flags_text(t1, "/dev/dri/renderD129", plan.VAAPI_FEATURES) == t1, "a rewrite changes nothing (no pile-up)")
t2 = user.flags_text(t1, None, ())
check("--enable-features=Foo,Bar\n" in t2 and "AcceleratedVideoDecodeLinuxGL" not in t2 and "render-node" not in t2
      and user.MARK not in t2,
      "without the video part our features and the override leave again; the user's own Foo,Bar stay "
      "(AcceleratedVideoEncoder they had too is counted as ours once merged)", t2)
check(user.flags_text(None, None, plan.VAAPI_FEATURES) == "%s\n%s\n--enable-features=%s\n" % (user.MARK, user.MERGED, F),
      "a new file: the marks and one --enable-features line", user.flags_text(None, None, plan.VAAPI_FEATURES))
check(user.flags_text("--enable-features=Foo\n", "/dev/dri/renderD128", ()) ==
      "--enable-features=Foo\n\n%s\n--render-node-override=/dev/dri/renderD128\n" % user.MARK,
      "an Electron flags file (no features): the user's --enable-features line is left alone")
for bad in ("org.example.Browser", "=x-flags.conf", "../evil=x-flags.conf", "org.example.Browser=../../x-flags.conf",
            "org.example.Browser=electron-flags.conf", "org.example.Browser=flags.txt", "a=x-flags.conf"):
    check(user.parse_browser(bad)[0] is None, "--browser %r is refused" % bad)
check(user.parse_browser("org.example.Browser=example-flags.conf")[0].endswith(
      "/.var/app/org.example.Browser/config/example-flags.conf"), "--browser names the app's own config folder")

# ---------------------------------------------------------------- M-16: hybrid laptops with a sleeping dGPU
APPF = ".var/app/org.example.Browser/config/example-flags.conf"
for prof in ("igpu-amd-asleep", "igpu-nvidia-asleep"):
    d = os.path.join(D, prof)
    os.makedirs(d)
    root = fakesys.build(d, prof)
    env = env_for(d, sysroot=root)
    home = env["HOME"]
    cfg = os.path.join(home, ".config")
    before = fakesys.tree(root)
    rc, out = run(["--user", "--browser", "org.example.Browser=example-flags.conf", "--dry-run"], env)
    check(rc == 0 and "dry run" in out and APPF in out and files_under(home) == [],
          "%s: --user --browser --dry-run names the app's flags file and writes nothing" % prof, out)
    rc, out = run(["--user", "--browser", "org.example.Browser=example-flags.conf"], env)
    check(rc == 0 and "hybrid laptop" in out, "%s: --user --browser" % prof, out)
    for f in (".config/chromium-flags.conf", APPF):
        t = read(os.path.join(home, f)) or ""
        check(t.count("--render-node-override=") == 1 and "--render-node-override=/dev/dri/renderD129\n" in t
              and "renderD128" not in t and t.count("--enable-features=") == 1 and "--enable-features=%s\n" % F in t,
              "%s: %s = the awake integrated GPU's renderD129 (not the sleeping discrete GPU's renderD128, the "
              "browser's default) + the video decoding features" % (prof, f), t)
    el = read(os.path.join(cfg, "electron-flags.conf")) or ""
    check("--render-node-override=/dev/dri/renderD129" in el,
          "%s: electron-flags.conf uses the integrated GPU render node" % prof, el)
    env_p = os.path.join(cfg, "environment.d/60-nfua-hwsetup-igpu.conf")
    if prof == "igpu-amd-asleep":
        check("DRI_PRIME=pci-0000_00_02_0" in (read(env_p) or ""),
              "%s: DRI_PRIME names the integrated GPU" % prof)
    else:
        check(not os.path.exists(env_p) and "prime-run %command%" in out,
              "%s: NVIDIA hybrid writes no DRI_PRIME env file and recommends prime-run" % prof, out)
    check(fakesys.tree(root) == before, "%s: the stand-in sysfs and /dev/dri are unchanged (read only)" % prof)
    # the drivers load the other way round at the next start: the app's own file follows too
    shutil.rmtree(root)
    fakesys.build(d, prof)
    for n in ("renderD128", "renderD129"):
        os.unlink(os.path.join(root, "dev/dri", n))
    os.rename(os.path.join(root, "sys/class/drm/renderD129"), os.path.join(root, "sys/class/drm/renderD130"))
    dev = os.path.realpath(os.path.join(root, "sys/class/drm/card1/device"))
    os.rename(os.path.join(dev, "drm/renderD129"), os.path.join(dev, "drm/renderD130"))
    fakesys.w(os.path.join(root, "dev/dri/renderD130"), "stand-in render node")
    fakesys.w(os.path.join(root, "dev/dri/renderD128"), "stand-in render node")
    rc, out = run(["--user", "--refresh"], env)
    t = read(os.path.join(home, APPF)) or ""
    check(rc == 0 and "renderD130 now" in out and "--render-node-override=/dev/dri/renderD130\n" in t
          and "--enable-features=%s\n" % F in t, "%s: --refresh moves the app's own flags file to renderD130" % prof,
          out + t)
    rc, out = run(["--user", "--undo"], env)
    check(rc == 0 and not os.path.exists(os.path.join(home, APPF))
          and not os.path.exists(os.path.join(cfg, "chromium-flags.conf")),
          "%s: --undo removes the app's flags file and chromium-flags.conf" % prof, (out, files_under(home)))

# no /dev/dri node for the integrated GPU: no override (a name that is not there would break the browser's GPU
# process), the video features still go in
d = os.path.join(D, "no-dev-nodes")
os.makedirs(d)
env = env_for(d, sysroot=fakesys.build(d, "igpu-amd-asleep", dev_nodes=False))
rc, out = run(["--user"], env)
t = read(os.path.join(env["HOME"], ".config/chromium-flags.conf")) or ""
check(rc == 0 and "not in /dev/dri" in out and "render-node-override" not in t and "--enable-features=%s" % F in t
      and not os.path.exists(os.path.join(env["HOME"], ".config/environment.d/60-nfua-hwsetup-igpu.conf")),
      "hybrid without the /dev/dri node: no override, no environment entry; the video features only", (out, t))

# one GPU on a Mesa driver: the video features only, no hybrid files
for prof in ("intel-only-laptop", "amd-desktop"):
    d = os.path.join(D, prof)
    os.makedirs(d)
    env = env_for(d, sysroot=fakesys.build(d, prof))
    home = env["HOME"]
    rc, out = run(["--user", "--browser", "org.example.Browser=example-flags.conf"], env)
    got = [f for f in files_under(home) if not f.startswith(".config/nfua-hwsetup/")]
    t = read(os.path.join(home, APPF)) or ""
    check(rc == 0 and got == [".config/chromium-flags.conf", APPF] and "render-node" not in t
          and "--enable-features=%s\n" % F in t, "%s: the video decoding features in both browser files, nothing else"
          % prof, (out, got, t))
    rc, out = run(["--user", "--refresh"], env)
    check(rc == 0 and read(os.path.join(home, APPF)) == t, "%s: --refresh leaves them as they are" % prof, out)
    rc, out = run(["--user", "--undo"], env)
    check(rc == 0 and [f for f in files_under(home) if not f.startswith(".config/nfua-hwsetup/")] == [],
          "%s: --undo removes them" % prof, files_under(home))

d = os.path.join(D, "bad-spec")
os.makedirs(d)
env = env_for(d, sysroot=fakesys.build(d, "intel-only-laptop"))
rc, out = run(["--user", "--browser", "../x=y-flags.conf"], env)
check(rc == 2 and files_under(env["HOME"]) == [], "a bad --browser value: exit 2, nothing written", out)
rc, out = run(["--user", "--undo", "--browser", "org.example.Browser=example-flags.conf"], env)
check(rc == 2, "--browser with --undo: usage error", out)

# ---------------------------------------------------------------- AUD-40: Mesa -> NVIDIA switch removes stale DRI_PRIME env
d = os.path.join(D, "switch-mesa-nv")
os.makedirs(d)
root = fakesys.build(d, "igpu-amd-asleep")
env = env_for(d, sysroot=root)
cfg = os.path.join(env["HOME"], ".config")
env_p = os.path.join(cfg, "environment.d/60-nfua-hwsetup-igpu.conf")
rc, out = run(["--user"], env)
check(rc == 0 and os.path.exists(env_p), "switch test: Mesa hybrid writes 60-nfua-hwsetup-igpu.conf", out)

# switch dGPU to nvidia (same render nodes: card0=nvidia renderD128, card1=i915 renderD129)
shutil.rmtree(root)
root = fakesys.build(d, "igpu-nvidia-asleep")
env["NFUA_SYSROOT"] = root
rc, out = run(["--user", "--dry-run"], env)
check(rc == 0 and "would remove stale" in out and os.path.exists(env_p),
      "switch test: --user --dry-run reports stale 60-nfua-hwsetup-igpu.conf without removing it", out)
rc, out = run(["--user", "--refresh"], env)
check(rc == 0 and not os.path.exists(env_p) and "--render-node-override=/dev/dri/renderD129"
      in (read(os.path.join(cfg, "chromium-flags.conf")) or ""),
      "switch test: --refresh on nvidia removes stale 60-nfua-hwsetup-igpu.conf and keeps render-node-override", out)
rc, out = run(["--user", "--refresh"], env)
check(rc == 0 and out.strip() == "", "switch test: second --refresh on nvidia is a no-op", out)

# switch back to Mesa: 60-nfua-hwsetup-igpu.conf is written again; user-edited file is preserved on next nvidia switch
shutil.rmtree(root)
root = fakesys.build(d, "igpu-amd-asleep")
env["NFUA_SYSROOT"] = root
rc, out = run(["--user", "--refresh"], env)
check(rc == 0 and "DRI_PRIME=pci-0000_00_02_0" in (read(env_p) or ""),
      "switch test: back on Mesa restores 60-nfua-hwsetup-igpu.conf", out)
with open(env_p, "a") as fh:
    fh.write("# user customization\n")
shutil.rmtree(root)
root = fakesys.build(d, "igpu-nvidia-asleep")
env["NFUA_SYSROOT"] = root
rc, out = run(["--user", "--refresh"], env)
check(rc == 0 and "# user customization" in (read(env_p) or ""),
      "switch test: user-modified 60-nfua-hwsetup-igpu.conf is left alone", out)

# ---------------------------------------------------------------- --user --auto (sign-in autostart)
# 1. this-pc: --auto writes nothing at all
d = os.path.join(D, "auto-pc")
os.makedirs(d)
e_pc = env_for(d, sysroot=fakesys.build(d, "this-pc"))
rc, out = run(["--user", "--auto"], e_pc)
check(rc == 0 and files_under(e_pc["HOME"]) == [], "--user --auto on this-pc writes nothing", (rc, out))

# 2. intel-only-laptop: --auto writes VA-API chromium flags, respects --undo opt-out, re-enables on --user
d = os.path.join(D, "auto-intel")
os.makedirs(d)
e_in = env_for(d, sysroot=fakesys.build(d, "intel-only-laptop"))
rc, out = run(["--user", "--auto", "--dry-run"], e_in)
check(rc == 0 and "Would write:" in out and files_under(e_in["HOME"]) == [],
      "--user --auto --dry-run plans VA-API flags without writing", out)
rc, out = run(["--user", "--auto"], e_in)
cf = os.path.join(e_in["HOME"], ".config/chromium-flags.conf")
check(rc == 0 and ("--enable-features=" + F) in (read(cf) or ""),
      "--user --auto on intel laptop writes VA-API chromium flags", out)
rc, out = run(["--user", "--undo"], e_in)
check(rc == 0 and not os.path.exists(cf), "--user --undo removes VA-API flags")
rc, out = run(["--user", "--auto"], e_in)
check(rc == 0 and not os.path.exists(cf), "--user --auto respects opt-out after --user --undo", out)
rc, out = run(["--user"], e_in)
check(rc == 0 and os.path.exists(cf), "explicit --user re-enables and writes flags again", out)

# 3. older-hybrid-laptop: --auto writes all hybrid + VA-API files and refreshes moved render node
d = os.path.join(D, "auto-hybrid")
os.makedirs(d)
r_hy = fakesys.build(d, "older-hybrid-laptop")
e_hy = env_for(d, sysroot=r_hy)
rc, out = run(["--user", "--auto"], e_hy)
cfg_hy = os.path.join(e_hy["HOME"], ".config")
check(rc == 0
      and "DRI_PRIME=pci-0000_00_02_0" in (read(os.path.join(cfg_hy, "environment.d/60-nfua-hwsetup-igpu.conf")) or "")
      and "--render-node-override=/dev/dri/renderD129" in (read(os.path.join(cfg_hy, "chromium-flags.conf")) or "")
      and "--render-node-override=/dev/dri/renderD129" in (read(os.path.join(cfg_hy, "electron-flags.conf")) or ""),
      "--user --auto on hybrid laptop writes environment.d + chromium + electron flags", out)
shutil.rmtree(r_hy)
fakesys.build(d, "older-hybrid-laptop", igpu_render=128, dgpu_render=129)
rc, out = run(["--user", "--auto"], e_hy)
check(rc == 0 and "--render-node-override=/dev/dri/renderD128" in (read(os.path.join(cfg_hy, "chromium-flags.conf")) or ""),
      "--user --auto refreshes moved render node on subsequent sign-in", out)

# 4. --user --auto targeting real home from agent session is refused (exit 3)
import pwd  # noqa: E402
real_home_dir = pwd.getpwuid(os.getuid()).pw_dir
refuse_env = env_for(os.path.join(D, "auto-refuse"),
                     sysroot=fakesys.build(os.path.join(D, "auto-refuse"), "intel-only-laptop"))
refuse_env["HOME"] = real_home_dir
refuse_env["CLAUDE_X"] = "1"
rc, out = run(["--user", "--auto"], refuse_env)
check(rc == 3 and "refusing to change the real home" in out,
      "--user --auto on real home from agent session is refused (exit 3)", (rc, out))

check(read(os.path.join(D, "sudo-called")) is None, "the M-16 runs never call sudo")

raise SystemExit(summary())
