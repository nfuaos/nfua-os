"""The data layer without a screen: the stand-in machine exactly, then ONE read-only pass over
the real machine (no root, nothing written; secrets never in the output)."""

import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
import fixture   # noqa: E402
import info   # noqa: E402
from nfua_common import cpu   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

t = Checks("model")
for name, val, secret in (("GITHUB_TOKEN", "x", True), ("DB_PASSWORD", "x", True), ("XAUTHORITY", "/run/x", True),
                          ("AWS_SECRET_ACCESS_KEY", "x", True), ("KEYBOARD", "us", False), ("EDITOR", "vim", False),
                          ("RANDOM", "A" * 40, True), ("PATH", "/usr/bin:/bin:/usr/local/bin:/home/user/.local/bin", False),
                          ("URL", "https://x/?token=1", True), ("HA", "~/.config/homeassistant/token", True),
                          ("LANG", "en_US.UTF-8", False), ("SSH_AUTH_SOCK", "/run/ssh", True),
                          ("CLAUDE_CODE_SESSION_ID", "e85df423-fb32", True), ("XDG_SESSION_ID", "2", True),
                          ("SESSIONID", "abc", True), ("XDG_SESSION_TYPE", "x11", False)):
    t.eq(info.is_secret(name, val), secret, "is_secret(%s)" % name)
# a hidden value must not leak through another variable that contains it (e.g. a session id in a path)
sid = "e85df423-fb32-4cdc-8f00-e1cf98d0a930"
shown = info.hide_secrets({"APP_SESSION_ID": sid, "APP_NOTES_DIR": "/tmp/app/%s/started" % sid,
                           "XDG_SESSION_ID": "2", "PATH": "/usr/2/bin", "EDITOR": "vim"})
t.eq(shown["APP_SESSION_ID"], info.HIDDEN, "hide_secrets: the session id row hidden")
t.eq(shown["APP_NOTES_DIR"], "/tmp/app/%s/started" % info.HIDDEN_PART, "hide_secrets: session id cut out of another path")
t.eq((shown["XDG_SESSION_ID"], shown["PATH"], shown["EDITOR"]), (info.HIDDEN, "/usr/2/bin", "vim"),
     "hide_secrets: short hidden values are not cut out of other values")

# Wave B1: the AI session's own variables (CLAUDE*) and session-id-like values never reach a page
for name, val, secret in (("CLAUDE_CODE_USER_EMAIL", "someone@example.org", True), ("BAGGAGE", "a=b", True),
                          ("INVOCATION_ID", "0123", True), ("APP_ACCOUNT_UUID", "x", True),
                          ("NOTES", "mail me at someone@example.org", True), ("HDR", "env=prod,trace_id=ab12", True),
                          ("MAIL", "/var/mail/user", False), ("UNIT", "getty@tty1.service", False), ("KEYMAP", "us", False), ("UUID_TOOL", "/usr/bin/uuidgen", True)):
    t.eq(info.is_secret(name, val), secret, "is_secret(%s)" % name)
t.ok(info.session_var("CLAUDE_CODE_SESSION_ID") and info.session_var("CLAUDECODE") and info.session_var("claude_x")
     and info.session_var("ANTIGRAVITY_AGENT") and info.session_var("AGY_SESSION")
     and not info.session_var("XCLAUDE") and not info.session_var("EDITOR"),
     "session_var: names matching automation prefixes")
u1, u2, u3 = ("e85df423-fb32-4cdc-8f00-e1cf98d0a930", "22ffd2cb-fd7a-487a-85ff-c5bb97fb38c5",
              "0a1b2c3d-1111-2222-3333-444455556666")
u4 = "9f8e7d6c-aaaa-bbbb-cccc-ddddeeeeffff"
t.eq(info.scrub_paths("/tmp/x-1000/-home-u-proj/%s/scratchpad/app" % u1), "/tmp/x-1000/-home-u-proj/(hidden)/scratchpad/app",
     "scrub_paths: a UUID folder in a temp path is cut out")
t.eq(info.scrub_paths("~/.tool/brain/%s/scratch/probe and /var/tmp/run-%s.log" % (u2, u3)),
     "~/.tool/brain/(hidden)/scratch/probe and /var/tmp/run-(hidden).log", "scrub_paths: home dot-folders, part of a name")
for keep in ("/run/media/user/%s" % u3, "/dev/disk/by-uuid/%s" % u3, "/media/user/%s/x" % u3, "root=UUID=%s ro" % u3,
             "/mnt/%s" % u3, "%s" % u3):
    t.eq(info.scrub_paths(keep), keep, "scrub_paths keeps device / mount paths and bare UUIDs: %s" % keep[:20])
u5 = "11223344-5566-7788-99aa-bbccddeeff00"
u6 = "ffeeddcc-bbaa-9988-7766-554433221100"
RS = fixture.build(tempfile.mkdtemp(prefix="msinfo-session-", dir=os.environ.get("W") or None))
fixture.w(RS, "/env.txt", "".join("%s=%s\n" % kv for kv in (
    ("CLAUDE_CODE_SESSION_ID", u1), ("CLAUDE_CODE_CHILD_NOTES_DIR", "/tmp/x-1000/p/%s/started" % u1),
    ("CLAUDE_CODE_ORGANIZATION_UUID", u3), ("CLAUDE_CODE_USER_EMAIL", "someone@example.org"),
    ("CLAUDE_EFFORT", "high"), ("CLAUDECODE", "1"),
    ("ANTIGRAVITY_AGENT", "1"), ("ANTIGRAVITY_SESSION_UUID", u5),
    ("AGY_SESSION", "1"), ("AGY_TRACE_UUID", u6),
    ("EDITOR", "vim"), ("PATH", "/usr/bin:/bin"), ("XDG_SESSION_TYPE", "x11"))))
fixture.w(RS, "/cmd/coredumpctl.txt",
          "Mon 2026-11-16 09:00:00 EET 777 1000 1000 SIGABRT none /tmp/x-1000/p/%s/scratchpad/build/app -\n" % u1 +
          "Mon 2026-11-16 08:00:00 EET 778 1000 1000 SIGSEGV present /home/u/.tool/brain/%s/scratch/probe 1M\n" % u2 +
          "Mon 2026-11-16 07:00:00 EET 779 1000 1000 SIGSEGV present /run/media/u/%s/game/run 1M\n" % u4 +
          "Mon 2026-11-16 06:00:00 EET 780 1000 1000 SIGSEGV present /run/media/u/%s/game/run 1M\n" % u3)
os.makedirs(os.path.join(RS, "proc", "4242"), exist_ok=True)
fixture.w(RS, "/proc/4242/maps", "7f00-7f10 r-xp 0 08:01 1 /tmp/x-1000/p/%s/lib/libprobe.so\n" % u1)
os.environ["NFUA_MSINFO_ENV_FILE"] = os.path.join(RS, "env.txt")
ss = info.Src(RS)
st = info.export_text(ss, info.tree())
t.eq([ln.split("\t")[0] for ln in st.splitlines() if info.session_var(ln.split("\t")[0])], [],
     "session vars: no agent-session variable on any page, not even the name")
t.ok(u1 not in st and u2 not in st and u5 not in st and u6 not in st and "someone@example.org" not in st,
     "session vars: the session ids and e-mail are on no page (export)")
t.ok("/run/media/u/%s/game/run" % u4 in st, "a mount path keeps its volume UUID")
t.ok(u3 not in st and "/run/media/u/(hidden)/game/run" in st,
     "a UUID a CLAUDE* variable holds is cut out everywhere, mount paths too")
t.eq([r[2] for r in info.rows_of(ss, info.find_page("Error Reporting")[1])][:2],
     ["/tmp/x-1000/p/(hidden)/scratchpad/build/app", "/home/u/.tool/brain/(hidden)/scratch/probe"],
     "Error Reporting: crash paths show (hidden) for the session ids (window and export alike)")
t.eq(info.loaded_modules(ss, 4242), [("libprobe.so", "/tmp/x-1000/p/(hidden)/lib/libprobe.so", info.NOT_AVAILABLE)],
     "Loaded Modules: the session id cut out of a library path")
t.eq([r[0] for r in info.environment(ss)], ["EDITOR", "PATH", "XDG_SESSION_TYPE"], "Environment Variables: CLAUDE* rows left out")

R = fixture.build(tempfile.mkdtemp(prefix="msinfo-model-", dir=os.environ.get("W") or None))
os.environ["NFUA_MSINFO_ENV_FILE"] = os.path.join(R, "env.txt")
s = info.Src(R)
names = [p[-1] for p, _ in info.walk(info.tree())]
t.eq(len(names), len(set(names)), "category names are unique (Find and --category use them)")
t.eq(len(names), 39, "39 categories")
t.eq(info.sharing(s), [("IRQ 27", "PME | aerdrv")], "shared IRQs")
t.eq(info.irqs(s)[:2], [("IRQ 0", "timer", "OK"), ("IRQ 8", "rtc0", "OK")], "IRQ names after the trigger word")
t.eq(info.dma(s), [("Channel 4", "cascade", "OK")], "DMA")
t.ok(all(r[0] == info.NEEDS_ROOT for r in info.iomem(s)), "zero memory ranges explained")
t.eq(info.connections(s)[0], ("TCP", "1 connection(s)", "", "Established"), "socket summary")
t.ok(("TCP", "127.0.0.1:8080", "", "Listening") in info.connections(s), "listening TCP socket decoded")
t.eq([r[0] for r in info.modules(s)], ["r8169", "snd_hda_intel", "testgpu"], "kernel drivers sorted")
t.eq(info.disks(s)[1:3], [("Model", "FASTDISK NVME 1TB"), ("Name", "/dev/nvme0n1")], "disks from lsblk")
t.eq([r for r in info.drives(s) if r[0] == "Description"][0], ("Description", "Partition"), "drive kind named")
t.eq(info.crashes(s), [("2026-11-16 09:00:00", "Application crash (SIGSEGV)", "/usr/bin/crashy", "PID 777, present")], "crashes")
t.eq(info.print_jobs(s), [("Office_Laser-12", "user", "2048", "Mon 16 Nov 2026 10:00:00")], "print jobs")
t.eq(info.find_page("display")[0], ("System Summary", "Components", "Display"), "find_page by name")
t.eq(info.find_page("System Summary > Components")[0], ("System Summary", "Components"), "find_page by path")
txt = info.export_text(s, info.tree())
t.ok(txt.count("\n[") >= 39 and "[Error Reporting]" in txt, "export has every category")
t.ok("ghp_supersecret" not in txt and "hunter2" not in txt, "export: no secret values")

# processor features from the stand-in's /proc/cpuinfo flags
OLD_LAPTOP = ("fpu vme de pse tsc msr pae mce cx8 apic sep mtrr pge mca cmov pat pse36 clflush mmx fxsr sse sse2 ss ht "
              "syscall nx rdtscp lm constant_tsc pni pclmulqdq monitor vmx est ssse3 cx16 pcid sse4_1 sse4_2 x2apic "
              "popcnt xsave avx f16c lahf_lm fsgsbase smep erms xsaveopt")      # a laptop processor without AVX2
V3 = OLD_LAPTOP + " fma movbe abm bmi1 bmi2 avx2 aes sha_ni"
V4 = V3 + " avx512f avx512dq avx512cd avx512bw avx512vl avx512_vnni"


def cpuinfo(*flag_lines):
    return "".join("processor\t: %d\nmodel name\t: Test CPU\nflags\t\t: %s\n\n" % (i, f)
                   for i, f in enumerate(flag_lines))


f = cpu.parse_flags(cpuinfo(OLD_LAPTOP, OLD_LAPTOP))
t.eq(cpu.x86_level(f), 2, "no AVX2: x86-64-v2")
have, missing, level = info.cpu_features(f)
t.ok("SSE4.2" in have and "AVX" in have.split(", ") and "AVX2" not in have, "no AVX2: AVX and SSE4.2 listed, AVX2 not", have)
t.eq(missing, "AVX2, FMA3, AVX-512", "no AVX2: the missing ones named")
t.eq(level, "x86-64-v2: programs built for x86-64-v3 (AVX2) or newer will not start", "no AVX2: the level says what it means")
have, missing, level = info.cpu_features(cpu.parse_flags(cpuinfo(V3)))
t.eq((missing, level), ("AVX-512", "x86-64-v3"), "with AVX2: v3, only AVX-512 missing")
t.ok("AVX2" in have and "SHA" in have and "AES-NI" in have, "with AVX2: AVX2 listed", have)
have, missing, level = info.cpu_features(cpu.parse_flags(cpuinfo(V4)))
t.eq((missing, level), ("None", "x86-64-v4"), "with AVX-512: v4, nothing missing")
t.ok(have.endswith("AVX-512 (F, CD, BW, DQ, VL, VNNI)"), "AVX-512 parts named", have)
t.eq(cpu.x86_level(cpu.parse_flags(cpuinfo(V3, OLD_LAPTOP))), 2, "flags all processors share (one lacks AVX2: no AVX2)")
t.eq(cpu.x86_level(cpu.parse_flags(cpuinfo(V3.replace(" movbe", "")))), 2, "v3 needs every one of its flags (no MOVBE: v2)")
t.eq(info.cpu_features(cpu.parse_flags("processor\t: 0\nFeatures\t: fp asimd\n\n")),
     (info.NOT_AVAILABLE,) * 3, "no x86 flags line: not available, nothing guessed")
for flags, want in ((OLD_LAPTOP, "AVX2, FMA3, AVX-512"), (V3, "AVX-512")):
    R2 = fixture.build(tempfile.mkdtemp(prefix="msinfo-cpu-", dir=os.environ.get("W") or None))
    fixture.w(R2, "/proc/cpuinfo", cpuinfo(flags, flags))
    rows = info.summary(info.Src(R2))
    names = [r[0] for r in rows]
    i = names.index("Processor")
    t.eq(names[i + 1:i + 4], ["Processor Features", "Processor Features Missing", "x86-64 Level"],
         "System Summary: the feature rows follow Processor")
    t.eq(dict(rows)["Processor Features Missing"], want, "System Summary on a stand-in: missing %s" % want)
t.eq(dict(info.summary(s))["x86-64 Level"], info.NOT_AVAILABLE, "the old stand-in (fpu svm sse2, no 64-bit flag lm): no level claimed")

# Wave C: the flags and the level are nfua_common.cpu's (0.2.37); no copy left in info.py
import ast   # noqa: E402
_tree = ast.parse(open(info.__file__, encoding="utf-8").read())
_defs = {n.name for n in ast.walk(_tree) if isinstance(n, ast.FunctionDef)}
_names = {n.id for n in ast.walk(_tree) if isinstance(n, ast.Name)} | {
    tg.id for n in ast.walk(_tree) if isinstance(n, ast.Assign) for tg in n.targets if isinstance(tg, ast.Name)}
t.eq(sorted(_defs & {"cpu_flags", "x86_level"}) + sorted(_names & {"X86_LEVELS"}), [],
     "info.py has no flag / level copy of its own (cpu_flags, x86_level, X86_LEVELS)")
t.ok(info.cpu is cpu, "info.py uses nfua_common.cpu")
_req = [n for n in ast.walk(_tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "require"
        and getattr(getattr(n.func, "value", None), "id", "") == "nfua_common"]
t.ok(any(len(c.args) == 2 and getattr(c.args[1], "value", "") == "0.2.37" for c in _req),
     "info.py asks for nfua_common 0.2.37 (nfua_common.require)")
# the one rule that changed: level 1 needs the whole psABI baseline, not "lm" alone (Programs and
# Features' rule, kept by the library). Real x86-64 processors list every baseline flag; only a made-up
# set tells the two apart: "lm" + the v2 flags without cmov / cx8 / fpu / fxsr / mmx / sse / sse2.
MADE_UP = "lm cx16 lahf_lm popcnt pni sse4_1 sse4_2 ssse3"
t.eq(cpu.x86_level(set(MADE_UP.split())), 0, "made-up flags (lm + v2, no baseline): level 0 (before Wave C: 2)")
t.eq(info.cpu_features(cpu.parse_flags(cpuinfo(MADE_UP)))[2], info.NOT_AVAILABLE,
     "made-up flags (lm + v2, no baseline): x86-64 Level Not Available (before Wave C: x86-64-v2 ...)")
t.eq(cpu.x86_level(set(OLD_LAPTOP.split()) - {"cmov"}), 0, "a real laptop's flags without cmov: no level (before: 2)")

# the real machine, read-only
os.environ.pop("NFUA_MSINFO_ENV_FILE")
real = info.Src("/")
txt = info.export_text(real, info.tree())
t.ok(len(txt) > 5000 and "[System Summary]" in txt, "real machine: a full report")
leaked = [k for k, v in os.environ.items() if info.is_secret(k, v) and len(v) >= 6 and v in txt]
t.eq(leaked, [], "real machine: no secret-looking value in the report")
tok = os.path.expanduser("~/.config/homeassistant/token")
if os.path.exists(tok):
    try:
        hat = open(tok).read().strip()
        t.ok(not hat or hat not in txt, "real machine: the HA token is not in the report")
    except OSError:
        pass
_sess = sorted({k for k in os.environ if info.session_var(k)})
t.eq([k for k in _sess if re.search(r"^%s\t" % re.escape(k), txt, re.M)], [],
     "real machine: no CLAUDE* variable in the report (%d in this environment)" % len(_sess))
_ids = sorted({u for k in _sess for u in info.UUID_RE.findall(os.environ[k])})
t.eq([u[:8] for u in _ids if u in txt], [], "real machine: no id of a CLAUDE* variable anywhere in the report (%d ids)" % len(_ids))
_in_paths = [m.group(0)[:30] for m in info.PATH_RE.finditer(txt)
             if not m.group(0).startswith(info.DEVICE_PATHS) and info.PATH_UUID.search(m.group(0))]
t.eq(_in_paths, [], "real machine: no UUID inside a non-device path (session folders, crash paths)")
t.ok(not [ln for ln in txt.splitlines() if info.EMAIL.search(ln)], "real machine: no e-mail address in the report")
t.ok(re.search(r"^OS Name\t\S", txt, re.M) is not None, "real machine: OS name read")
t.ok(re.search(r"^x86-64 Level\tx86-64", txt, re.M) is not None and "\nProcessor Features\t" in txt,
     "real machine: processor features read from /proc/cpuinfo")
_real = cpu.parse_flags(real.read("/proc/cpuinfo") or "")
if _real is not None and "lm" in _real:      # an x86-64 machine: the library's level = the old "lm" rule's
    _old = 0 if "lm" not in _real else 1
    for _n, _need in ((2, cpu.LEVELS[2]), (3, cpu.LEVELS[3]), (4, cpu.LEVELS[4])):
        if not all(f in _real for f in _need):
            break
        _old = _n
    t.eq(cpu.x86_level(_real), _old, "real machine: the x86-64 level is the same as with the old rule")
    t.eq(cpu.parse_flags(real.read("/proc/cpuinfo")), cpu.flags(), "real machine: the same flags as nfua_common.cpu.flags()")
sys.exit(t.finish())
