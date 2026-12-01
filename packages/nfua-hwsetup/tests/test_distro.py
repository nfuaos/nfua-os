"""install.py --distro into fake installer targets (folders below the test's own fence, never "/"): the
RAM-scaled memory defaults (4 / 16 / 64 GiB stand-ins, the floor and the cap), zram, the crash dump cap,
the NVIDIA drop-ins, the first-boot unit, the Wi-Fi country from the locale / time zone, the record, the
backups, --undo, --dry-run --json, the refusals ("/", the running root's file system, a Claude session)
and the HARD RULE: a target that has its own tuning keeps it byte for byte."""
import json
import os
import struct

from common import check, env_for, read, run, summary, workdir
import fakesys

from nfua_hwsetup import distro, helper

D = workdir("distro")
GIB = 1 << 30
SAMPLE_UNIT = "[Unit]\nDescription=stand-in unit\n[Service]\nExecStart=/usr/bin/true\n"
STOCK_GRUB = ("GRUB_DEFAULT=0\nGRUB_TIMEOUT_STYLE=hidden\nGRUB_TIMEOUT=0\n"
              "GRUB_DISTRIBUTOR=`( . /etc/os-release; echo ${NAME:-Ubuntu} ) 2>/dev/null || echo Ubuntu`\n"
              "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet splash\"\nGRUB_CMDLINE_LINUX=\"\"\n")


def regdb(path, codes):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = struct.pack(">II", 0x52474442, 20)
    for i, c in enumerate(codes):
        data += c.encode() + struct.pack(">H", 100 + i)
    data += b"\0\0\0\0" + b"\0" * 64
    with open(path, "wb") as fh:
        fh.write(data)


def zoneinfo(root):
    z = os.path.join(root, "usr/share/zoneinfo")
    fakesys.w(os.path.join(z, "zone.tab"), "# stand-in\nUA\t+5026+03031\tEurope/Kyiv\tmost of Ukraine\n"
              "GB\t+513030-0000731\tEurope/London\nDE\t+5230+01322\tEurope/Berlin\tmost of Germany\n"
              "AQ\t-7750+16636\tAntarctica/McMurdo\tNew Zealand time")
    fakesys.w(os.path.join(z, "zone1970.tab"), "# stand-in\nUA\t+5026+03031\tEurope/Kyiv\n"
              "PT,ES\t+3843-00908\tEurope/Lisbon")
    fakesys.w(os.path.join(z, "iso3166.tab"), "# stand-in\nUA\tUkraine\nGB\tBritain (UK)\nDE\tGermany\nUS\tUnited States\n"
              "AQ\tAntarctica\nPT\tPortugal\nES\tSpain")
    fakesys.w(os.path.join(z, "tzdata.zi"), "L Europe/Kyiv Europe/Kiev\nL Europe/London GB")


def target(name, locale="LANG=en_US.UTF-8", tz="Europe/Kyiv", zram_gen=True, zstd="backend", nvidia=(),
           gpu_manager=True, stock_gm=False, tables=True, db=("00", "UA", "GB", "DE", "US", "PT"), grub=True):
    t = os.path.join(D, name, "target")
    os.makedirs(os.path.join(t, "etc/sysctl.d"))
    if grub:                                    # the archive's GRUB defaults, as the image carries them
        fakesys.w(os.path.join(t, "etc/default/grub"), STOCK_GRUB.rstrip("\n"))
        fakesys.w(os.path.join(t, "usr/sbin/update-grub"), "#!/bin/sh\nexit 0")
    if locale is not None:
        fakesys.w(os.path.join(t, "etc/default/locale"), locale)
    if tz:
        fakesys.w(os.path.join(t, "etc/timezone"), tz)
    if zram_gen:
        fakesys.w(os.path.join(t, "usr/lib/systemd/system-generators/zram-generator"), "stand-in")
    if zstd == "backend":
        fakesys.w(os.path.join(t, "boot/config-7.0.0-1-generic"), "CONFIG_ZRAM=m\nCONFIG_ZRAM_BACKEND_LZ4=y\n"
                  "CONFIG_ZRAM_BACKEND_ZSTD=y\nCONFIG_CRYPTO_ZSTD=m")
    elif zstd == "none":
        fakesys.w(os.path.join(t, "boot/config-7.0.0-1-generic"), "CONFIG_ZRAM=m\nCONFIG_ZRAM_BACKEND_LZO=y\n"
                  "# CONFIG_ZRAM_BACKEND_ZSTD is not set\nCONFIG_CRYPTO_ZSTD=m")
    elif zstd == "old-crypto":
        fakesys.w(os.path.join(t, "boot/config-5.15.0-1-generic"), "CONFIG_ZRAM=m\nCONFIG_CRYPTO_ZSTD=m")
    for u in nvidia:
        fakesys.w(os.path.join(t, "usr/lib/systemd/system", u), SAMPLE_UNIT)
    if gpu_manager:
        fakesys.w(os.path.join(t, "usr/bin/gpu-manager"), "#!/bin/sh\nexit 0")
    if stock_gm:
        fakesys.w(os.path.join(t, "usr/lib/systemd/system/gpu-manager.service"), SAMPLE_UNIT)
    if stock_gm == "enabled":
        os.makedirs(os.path.join(t, "etc/systemd/system/display-manager.service.wants"))
        os.symlink("/usr/lib/systemd/system/gpu-manager.service",
                   os.path.join(t, "etc/systemd/system/display-manager.service.wants/gpu-manager.service"))
    if tables:
        zoneinfo(t)
    if db:
        regdb(os.path.join(t, "usr/lib/firmware/regulatory.db"), db)
    return t


def sysroot(name, ram_kib=16 * 1024 * 1024):
    """The running installer's stand-in: /proc/meminfo, no zone tables (the host's never count)."""
    s = os.path.join(D, name, "running")
    fakesys.w(os.path.join(s, "proc/meminfo"), "MemTotal:       %d kB\nMemFree:        1000 kB" % ram_kib)
    return s


def envs(name, **kw):
    return env_for(os.path.join(D, name), sysroot=sysroot(name, **kw))


def f(t, p):
    return os.path.join(t, p.lstrip("/"))


def plan_json(t, env, *extra):
    rc, out = run(["--distro", "--target", t, "--dry-run", "--json"] + list(extra), env)
    try:
        return rc, json.loads(out)
    except ValueError:
        return rc, {"raw": out}


def part(js, pid):
    return next((p for p in js.get("parts", []) if p["id"] == pid), {})


# ---------------------------------------------------------------- the formula
check(distro.min_free_kib(4 * GIB) == 65536, "4 GiB: 1 % = 41943 KiB is below the floor: 65536 KiB")
check(distro.min_free_kib(16 * GIB) == 167772, "16 GiB: 1 % = 167772 KiB")
check(distro.min_free_kib(64 * GIB) == 671089, "64 GiB: 1 % = 671089 KiB")
check(distro.min_free_kib(1 * GIB) == 65536 and distro.min_free_kib(6 * GIB) == 65536,
      "the floor: 1 GiB and 6 GiB both get 65536 KiB (64 MiB)")
check(distro.min_free_kib(int(6.4 * GIB)) == 67109, "just above the floor (6.4 GiB): 1 %")
check(distro.min_free_kib(128 * GIB) == 1048576 and distro.min_free_kib(1024 * GIB) == 1048576,
      "the cap: 128 GiB and 1 TiB both get 1048576 KiB (1 GiB)")

for gib, want in ((4, 65536), (16, 167772), (64, 671089)):
    name = "ram%d" % gib
    t = target(name)
    env = envs(name)
    rc, out = run(["--distro", "--target", t, "--ram-bytes", str(gib * GIB)], env)
    text = read(f(t, distro.MEMORY)) or ""
    check(rc == 0 and "vm.min_free_kbytes = %d\n" % want in text and "vm.swappiness = 100\n" in text,
          "%d GiB stand-in: vm.min_free_kbytes = %d, swappiness 100 with zram" % (gib, want), out + text)
    check("1 % of RAM" in text and "at least 65536 KiB" in text and "at most 1048576 KiB" in text and distro.MARK in text,
          "%d GiB: the header explains the formula" % gib, text)
t = target("meminfo")
rc, js = plan_json(t, envs("meminfo", ram_kib=4 * 1024 * 1024))
check(rc == 0 and js["values"]["ram_bytes"] == 4 * GIB and "meminfo" in js["values"]["ram_from"]
      and "vm.min_free_kbytes = 65536" in part(js, "memory")["files"][0]["text"],
      "no --ram-bytes: the RAM comes from /proc/meminfo (MemTotal)", js)
rc, out = run(["--distro", "--target", t, "--dry-run"], env_for(os.path.join(D, "meminfo"),
                                                                  sysroot=os.path.join(D, "meminfo", "nothing")))
check(rc == 0 and "RAM size is not known" in out, "no RAM size at all: the memory file is not written", out)

# ---------------------------------------------------------------- one full install, the record, idempotence, undo
t = target("full", nvidia=distro.NV_UNITS[:-1])
env = envs("full")
old = b"# a file an older image left at this name\nkernel.example = 1\n"
fakesys.w(f(t, distro.MEMORY), old.decode().rstrip("\n"))
old = read(f(t, distro.MEMORY), "rb")
before = fakesys.tree(t)
rc, js = plan_json(t, env)
check(rc == 0 and fakesys.tree(t) == before, "--dry-run --json writes nothing", js)
check(js.get("target") == os.path.realpath(t) and js.get("refused") is None and
      [p["id"] for p in js.get("parts", [])] == ["memory", "zram", "coredump", "nvidia", "gpu-firstboot", "regdomain",
                                                "distributor"],
      "--dry-run --json: the target, no refusal, the seven parts in order", js)
check(all(p["install"] for p in js["parts"]), "a fresh NVIDIA target with gpu-manager: every part plans", js["parts"])
check(js["values"]["country"] == "UA" and "Europe/Kyiv" in js["values"]["country_from"],
      "LANG=en_US + Europe/Kyiv: UA from the time zone (the language does not say where the computer is)", js["values"])
rc, out = run(["--distro", "--target", t, "--dry-run"], env)
check(rc == 0 and "would write " + distro.MEMORY in out and fakesys.tree(t) == before, "--dry-run lists, changes nothing",
      out)
rc, out = run(["--distro", "--target", t], env)
check(rc == 0, "--distro into the fake target", out)
z = read(f(t, distro.ZRAM)) or ""
check("[zram0]\nzram-size = ram\ncompression-algorithm = zstd\n" in z, "zram: zram-size = ram + zstd", z)
check("[Coredump]\nMaxUse=150M\n" in (read(f(t, distro.COREDUMP)) or ""), "coredump.conf.d: MaxUse=150M")
for u in distro.NV_UNITS[:-1]:
    dd = read(f(t, "/etc/systemd/system/%s.d/%s" % (u, distro.NV_DROPIN))) or ""
    check("[Unit]\nConditionPathExists=/proc/driver/nvidia/gpus\n" in dd, "%s: starts only with the driver" % u, dd)
wait = read(f(t, "/etc/systemd/system/nvidia-persistenced.service.d/" + distro.NV_WAIT)) or ""
check("ExecStartPre=" in wait and "/dev/nvidiactl" in wait and "-ge 50" in wait,
      "the persistence daemon waits up to 10 s for the device files (H-41)", wait)
check(not os.path.exists(f(t, "/etc/systemd/system/nvidia-powerd.service.d/" + distro.NV_WAIT)),
      "the wait goes to the persistence daemon only")
unit = read(f(t, distro.FIRSTBOOT_UNIT)) or ""
check("Before=display-manager.service" in unit and "WantedBy=display-manager.service" in unit and
      "ExecStart=-/bin/sh " + distro.FIRSTBOOT_SCRIPT in unit and "TimeoutStartSec=90" in unit and
      "Type=oneshot" in unit and "Requires" not in unit and "RequiredBy" not in unit,
      "first-boot unit: before the display manager, wanted (never required), failure ignored, 90 s limit", unit)
lk = f(t, distro.FIRSTBOOT_LINK)
check(os.path.islink(lk) and os.readlink(lk) == distro.FIRSTBOOT_UNIT, "first-boot unit enabled (wants link)")
check(oct(os.stat(f(t, distro.FIRSTBOOT_SCRIPT)).st_mode & 0o777) == "0o755", "first-boot script 755")
rd = read(f(t, distro.REGDOM)) or ""
check("options cfg80211 ieee80211_regdom=UA\n" in rd and "time zone Europe/Kyiv" in rd,
      "the Wi-Fi country UA in modprobe.d, saying where it came from", rd)
gd = read(f(t, "/etc/default/grub.d/60-nfua-distributor.cfg")) or ""
check('\nGRUB_DISTRIBUTOR="NFUA OS"\n' in gd and distro.MARK in gd, "the GRUB name drop-in in the target", gd)
check(oct(os.stat(f(t, "/etc/grub.d/06_nfua_menu_colors")).st_mode & 0o777) == "0o755", "the menu colour script 755")
rec = json.loads(read(f(t, distro.RECORD)) or "{}")
check(set(rec.get("files", {})) >= {distro.MEMORY, distro.ZRAM, distro.COREDUMP, distro.REGDOM, distro.FIRSTBOOT_UNIT,
                                    "/etc/default/grub.d/60-nfua-distributor.cfg", "/etc/grub.d/06_nfua_menu_colors"}
      and rec.get("links") == {distro.FIRSTBOOT_LINK: distro.FIRSTBOOT_UNIT}, "the record in the target lists it all", rec)
bk = rec["files"][distro.MEMORY]["backup"]
check(bk and bk.startswith(distro.BACKUP_DIR + "/") and read(f(t, bk), "rb") == old,
      "the file found at that name was backed up first", bk)
after = fakesys.tree(t)
rc, out = run(["--distro", "--target", t], env)
check(rc == 0 and "would" not in out and out.count("is current") >= 12 and
      {k: v for k, v in fakesys.tree(t).items() if not k.endswith("distro-record.json")} ==
      {k: v for k, v in after.items() if not k.endswith("distro-record.json")},
      "a second run: everything current, nothing rewritten", out)
with open(f(t, distro.COREDUMP), "a") as fh:
    fh.write("# a local edit\n")
rc, out = run(["--distro", "--target", t, "--undo", "--dry-run"], env)
check(rc == 0 and os.path.exists(f(t, distro.ZRAM)) and "would remove " + distro.ZRAM in out, "--undo --dry-run changes nothing",
      out)
rc, out = run(["--distro", "--target", t, "--undo"], env)
check(rc == 0 and read(f(t, distro.MEMORY), "rb") == old, "--undo put the older file back", out)
check(not os.path.exists(f(t, distro.ZRAM)) and not os.path.exists(f(t, distro.REGDOM)) and not os.path.lexists(lk)
      and not os.path.exists(f(t, distro.FIRSTBOOT_UNIT)) and not os.path.exists(f(t, "/etc/default/grub.d/60-nfua-distributor.cfg"))
      and not os.path.exists(f(t, "/etc/grub.d/06_nfua_menu_colors")), "--undo removed its files and the wants link")
check(os.path.exists(f(t, distro.COREDUMP)) and "changed since it was written: left alone" in out,
      "--undo leaves a file changed since alone and says so", out)
check(list(json.loads(read(f(t, distro.RECORD)) or "{}").get("files", {})) == [distro.COREDUMP],
      "the record keeps only the file left alone")

# ---------------------------------------------------------------- the HARD RULE: a target with its own tuning keeps it
t = target("own", nvidia=("nvidia-persistenced.service", "nvidia-suspend.service"))
own = {"/etc/sysctl.d/90-desktop-tuning.conf": "vm.swappiness = 10\n",
       "/etc/sysctl.d/94-memory-headroom.conf": "vm.min_free_kbytes = 1048576\n",
       distro.ZRAM: "# own\n[zram0]\nzram-size = 16384\ncompression-algorithm = zstd\nswap-priority = 100\n",
       "/etc/systemd/coredump.conf": "[Coredump]\nMaxUse=2G\n",
       "/etc/systemd/system/nvidia-persistenced.service.d/50-own-wait-for-devices.conf":
           "[Service]\nExecStartPre=/bin/sh -c 'until [ -e /dev/nvidiactl ]; do sleep 0.2; done'\n",
       "/etc/systemd/system/nvidia-suspend.service.d/10-own.conf": "[Unit]\nConditionPathExists=/proc/driver/nvidia/gpus\n",
       "/etc/modprobe.d/own-wifi.conf": "options cfg80211 ieee80211_regdom=DE\n"}
for p, text in own.items():
    fakesys.w(f(t, p), text.rstrip("\n"))
before = {p: read(f(t, p), "rb") for p in own}
env = envs("own")
rc, js = plan_json(t, env)
check(not part(js, "memory")["install"] and "90-desktop-tuning.conf" in part(js, "memory")["why"]
      and "94-memory-headroom.conf" in part(js, "memory")["why"], "own vm.swappiness and vm.min_free_kbytes: left alone",
      part(js, "memory"))
check(not part(js, "zram")["install"] and "own zram configuration" in part(js, "zram")["why"], "own zram config: left alone")
check(not part(js, "coredump")["install"] and "MaxUse=2G" in part(js, "coredump")["why"], "own MaxUse: left alone")
nv = part(js, "nvidia")
check(nv["install"] and [x["path"] for x in nv["files"]] ==
      ["/etc/systemd/system/nvidia-persistenced.service.d/" + distro.NV_DROPIN] and
      any("already waits" in n for n in nv["notes"]) and any("already conditional" in n for n in nv["notes"]),
      "NVIDIA: an existing condition and an existing wait are left alone; only the missing condition is added", nv)
check(not part(js, "regdomain")["install"] and "own-wifi.conf" in part(js, "regdomain")["why"],
      "own Wi-Fi country option: left alone", part(js, "regdomain"))
rc, out = run(["--distro", "--target", t], env)
check(rc == 0 and all(read(f(t, p), "rb") == before[p] for p in own), "own tuning byte for byte unchanged after a run", out)
check(not os.path.exists(f(t, distro.MEMORY)) and not os.path.exists(f(t, distro.REGDOM)),
      "no memory file and no Wi-Fi file of ours next to the own ones")

t = target("own-zram-only")
fakesys.w(f(t, distro.ZRAM), "[zram0]\nzram-size = 8192")
rc, js = plan_json(t, envs("own-zram-only"))
check("vm.swappiness = 100" in part(js, "memory")["files"][0]["text"],
      "the target's own zram config counts as zram: swappiness 100 still set", part(js, "memory"))

# ---------------------------------------------------------------- zram conditions
t = target("nozstd", zstd="none")
rc, js = plan_json(t, envs("nozstd"))
z = part(js, "zram")["files"][0]["text"]
check("zram-size = ram" in z and "compression-algorithm" not in z.split("[zram0]")[1],
      "kernel without zram's zstd backend: zram-size = ram, the default compression", z)
t = target("oldcrypto", zstd="old-crypto")
rc, js = plan_json(t, envs("oldcrypto"))
check("compression-algorithm = zstd" in part(js, "zram")["files"][0]["text"],
      "an older kernel without the backend list: CONFIG_CRYPTO_ZSTD decides")
t = target("nogen", zram_gen=False)
rc, js = plan_json(t, envs("nogen"))
check(not part(js, "zram")["install"] and "not installed" in part(js, "zram")["why"],
      "no zram generator in the target: no zram file", part(js, "zram"))
check("vm.swappiness" not in part(js, "memory")["files"][0]["text"].split("# Remove")[1] and
      any("no zram" in n for n in part(js, "memory")["notes"]),
      "... and no swappiness 100 (only vm.min_free_kbytes)", part(js, "memory"))

# ---------------------------------------------------------------- NVIDIA and gpu-manager conditions
t = target("plain", nvidia=(), gpu_manager=False)
rc, js = plan_json(t, envs("plain"))
check(not part(js, "nvidia")["install"] and "not the NVIDIA variant" in part(js, "nvidia")["why"],
      "no NVIDIA unit in the target: no drop-in", part(js, "nvidia"))
check(not part(js, "gpu-firstboot")["install"] and "not installed" in part(js, "gpu-firstboot")["why"],
      "no gpu-manager in the target: no first-boot unit", part(js, "gpu-firstboot"))
t = target("powerlimit", nvidia=("gpu-power-limit.service",))
rc, js = plan_json(t, envs("powerlimit"))
check([x["path"] for x in part(js, "nvidia")["files"]] ==
      ["/etc/systemd/system/gpu-power-limit.service.d/" + distro.NV_DROPIN],
      "a target that carries a gpu-power-limit unit gets the condition too", part(js, "nvidia"))
t = target("stockgm", stock_gm="enabled")
rc, js = plan_json(t, envs("stockgm"))
check(part(js, "gpu-firstboot")["install"] and any("gpu-manager.service is enabled" in n and "never runs it a second"
                                                     in n for n in part(js, "gpu-firstboot")["notes"]),
      "the distribution's own gpu-manager.service enabled: the one-shot only keeps the fingerprint (said)",
      part(js, "gpu-firstboot"))
check(distro.stock_gpu_manager(t) == "enabled", "stock_gpu_manager(): enabled")
t = target("stockoff", stock_gm="disabled")
rc, js = plan_json(t, envs("stockoff"))
check(any("is disabled in the target" in n for n in part(js, "gpu-firstboot")["notes"]),
      "the distribution's unit installed but not enabled: the one-shot runs gpu-manager (said)", part(js, "gpu-firstboot"))
check(distro.stock_gpu_manager(target("nostock")) == "missing", "stock_gpu_manager(): missing")

# ---------------------------------------------------------------- the Wi-Fi country
CASES = (
    ("regional", "LANG=en_US.UTF-8\nLC_ADDRESS=uk_UA.UTF-8\nLC_TIME=uk_UA.UTF-8", "UTC", (), "UA", "LC_ADDRESS"),
    ("uk", "LANG=uk_UA.UTF-8", "Europe/Kyiv", (), "UA", "time zone"),
    ("oldname", "LANG=C.UTF-8", "Europe/Kiev", (), "UA", "Europe/Kiev"),
    ("lang-utc", "LANG=en_GB.UTF-8", "Etc/UTC", (), "GB", "LANG=en_GB"),
    ("none", "LANG=C.UTF-8", "UTC", (), None, "world rules stay"),
    ("args", "LANG=en_US.UTF-8", "Europe/Kyiv", ("--locale", "de_DE.UTF-8", "--timezone", "Europe/Berlin"), "DE",
     "Europe/Berlin"),
    ("zone1970", "LANG=C", "Europe/Lisbon", (), "PT", "Europe/Lisbon"),
    ("notindb", "LANG=C", "Antarctica/McMurdo", (), None, "not in the wireless regulatory database"),
)
for name, loc, tz, extra, want, why in CASES:
    t = target("c-" + name, locale=loc, tz=tz)
    rc, js = plan_json(t, envs("c-" + name), *extra)
    v = js.get("values", {})
    p = part(js, "regdomain")
    check(v.get("country") == want and why in v.get("country_from", "") and p.get("install") == bool(want),
          "Wi-Fi country %s: %s (%s)" % (name, want or "world rules", why), v)
t = target("localtime", locale=None, tz=None)
os.makedirs(f(t, "etc"), exist_ok=True)
os.symlink("/usr/share/zoneinfo/Europe/London", f(t, "etc/localtime"))
rc, js = plan_json(t, envs("localtime"))
check(js["values"]["timezone"] == "Europe/London" and js["values"]["country"] == "GB",
      "no etc/timezone: the etc/localtime link names the zone (read, not followed)", js["values"])
t = target("nodb", locale="LANG=uk_UA.UTF-8", tz="UTC", db=None)
rc, js = plan_json(t, envs("nodb"))
check(js["values"]["country"] == "UA", "no regulatory database: the zone tables' ISO 3166 list validates", js["values"])
t = target("notables", locale="LANG=uk_UA.UTF-8", tz="Europe/Kyiv", db=None, tables=False)
rc, js = plan_json(t, envs("notables"))
check(js["values"]["country"] is None and not part(js, "regdomain")["install"],
      "no database and no tables (here or on the running stand-in): nothing is valid, the world rules stay", js["values"])
check(helper.territory("uk_UA.UTF-8") == "UA" and helper.territory("sr_RS@latin") == "RS" and
      helper.territory("C.UTF-8") is None and helper.territory("en_150") is None and helper.territory("") is None,
      "territory(): uk_UA.UTF-8 -> UA, sr_RS@latin -> RS, C / en_150 / empty -> none")

# ---------------------------------------------------------------- refusals
t = target("refuse")
env = envs("refuse")
for args, label in ((["--target", "/"], "/"), (["--target", "/", "--json"], "/ with --json"),
                    (["--target", "/."], "/. (the same root by device + inode)"),
                    (["--target", os.path.expanduser("~")], "the real home (on the running root's file system)"),
                    (["--target", "relative/path"], "a relative path"),
                    (["--target", os.path.join(D, "missing")], "a missing folder"),
                    (["--target", os.path.join(D, "refuse")], "a folder without etc")):
    before = fakesys.tree(t)
    rc, out = run(["--distro", "--dry-run"] + args, env)
    check(rc == 2 and "install.py --distro:" in out and fakesys.tree(t) == before, "refused even as a dry run: " + label, out)
rc, out = run(["--distro", "--target", "/"], env)
check(rc == 2 and "running system's own root" in out, "--distro --target / (not a dry run): refused", out)
rc, js = plan_json("/", env)
check(rc == 2 and "running system's own root" in (js.get("refused") or ""), "--dry-run --json --target /: the refusal as JSON",
      js)
for k, v in (("CLAUDE_X", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
    rc, out = run(["--distro", "--target", t], dict(env, **{k: v}))
    check(rc == 2 and "automation session" in out and not os.path.exists(f(t, distro.MEMORY)),
          "from an agent session (%s): writing refused" % k, out)
rc, out = run(["--distro", "--target", t, "--dry-run"], dict(env, CLAUDE_X="1"))
check(rc == 0 and "would write" in out, "from an automation session: the dry run is allowed", out)
rc, out = run(["--distro", "--target", t, "--undo"], dict(env, CLAUDE_X="1"))
check(rc == 2 and "automation session" in out, "from an automation session: --undo refused")
fence = os.path.join(D, "refuse", "fence")
os.makedirs(fence)
rc, out = run(["--distro", "--target", t], dict(env, NFUA_COMMON_INSTALL_FENCE=fence))
check(rc == 2 and "test harness" in out and not os.path.exists(f(t, distro.MEMORY)),
      "inside a harness a target outside the test's fence is refused", out)
check(distro.target_problem("/", {}) and distro.target_problem("/", {}).startswith("--target / is the running"),
      "target_problem('/') in-process")
for args in (["--distro", "--target", t, "--json"], ["--distro", "--target", t, "--undo", "--ram-bytes", "1"],
             ["--distro", "--target", t, "--ram-bytes", "lots", "--dry-run"], ["--distro", "--dry-run"],
             ["--distro", "--target", t, "--target", t], ["--distro", "--target", t, "--skip", "route"],
             ["--system", "--target", t], ["--distro", "--target", t, "--ram-bytes", "0", "--dry-run"]):
    rc, out = run(args, env)
    check(rc == 2, "usage refused: %s" % " ".join(a.replace(D, "<test>") for a in args), out)

# ---------------------------------------------------------------- the ISO's call: python3 -I -B <installed copy>/install.py
# --distro ..., cwd elsewhere, HOME unset, no harness or library variables, the library importable from the
# normal path (here: next to the copy, as dist-packages would be), nothing written next to the program (-B)
import shutil  # noqa: E402
import subprocess  # noqa: E402
from common import LIB, REPO  # noqa: E402
inst = os.path.join(D, "iso", "usr/lib/nfua/nfua-hwsetup")
shutil.copytree(REPO, inst, ignore=shutil.ignore_patterns(".git", "__pycache__", "tests", "shots"))
os.symlink(os.path.join(LIB, "nfua_common"), os.path.join(inst, "nfua_common"))
t = target("iso-target", nvidia=("nvidia-persistenced.service",))
iso_env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "NFUA_COMMON": os.path.join(D, "iso", "none"),
           "NFUA_SYSROOT": sysroot("iso-target")}
p = subprocess.run(["python3", "-I", "-B", os.path.join(inst, "install.py"), "--distro", "--target", t, "--ram-bytes",
                    str(8 * GIB), "--locale", "uk_UA.UTF-8", "--timezone", "Europe/Kyiv"],
                   cwd="/", env=iso_env, capture_output=True, text=True, timeout=120)
check(p.returncode == 0 and "Done." in p.stdout, "the ISO's call (-I -B, cwd /, HOME unset, no harness variables) works",
      p.stdout[-600:] + p.stderr[-600:])
check("vm.min_free_kbytes = 83886" in (read(f(t, distro.MEMORY)) or "") and
      "ieee80211_regdom=UA" in (read(f(t, distro.REGDOM)) or "") and
      os.path.exists(f(t, "/etc/systemd/system/nvidia-persistenced.service.d/" + distro.NV_DROPIN)),
      "... and wrote the target: 8 GiB -> 83886 KiB, UA, the NVIDIA drop-in")
pyc = [d for d, _s, _f in os.walk(inst) if d.endswith("__pycache__")]
check(not pyc, "-B: no __pycache__ next to the installed program", pyc)
p = subprocess.run(["python3", "-I", "-B", os.path.join(inst, "install.py"), "--distro", "--target", "/"],
                   cwd="/", env=iso_env, capture_output=True, text=True, timeout=120)
check(p.returncode == 2 and "running system's own root" in p.stdout, "the ISO's call with --target /: refused", p.stdout)

# ---------------------------------------------------------------- euid 0: only --distro and --boot run
import install  # noqa: E402
import contextlib  # noqa: E402
import io  # noqa: E402
for args in (["--system", "--dry-run"], ["--plan"], ["--user", "--dry-run"], ["--system", "--status"]):
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        rc = install.main(args, euid=0)
    check(rc == 2 and "only --distro and --boot run" in buf.getvalue(), "euid 0: %s refused" % " ".join(args), buf.getvalue())
buf = io.StringIO()
os.environ["NFUA_SYSROOT"] = sysroot("refuse")
try:
    with contextlib.redirect_stdout(buf):
        rc = install.main(["--boot", "--root", t, "--dry-run", "--json"], euid=0)
finally:
    os.environ.pop("NFUA_SYSROOT")
check(rc == 0 and json.loads(buf.getvalue()).get("root") == os.path.realpath(t), "euid 0: --boot --dry-run runs",
      buf.getvalue()[:300])
buf = io.StringIO()
os.environ["NFUA_SYSROOT"] = sysroot("refuse")
try:
    with contextlib.redirect_stdout(buf):
        rc = install.main(["--distro", "--target", t, "--dry-run", "--json"], euid=0)
finally:
    os.environ.pop("NFUA_SYSROOT")
check(rc == 0 and json.loads(buf.getvalue()).get("target") == os.path.realpath(t), "euid 0: --distro runs", buf.getvalue()[:300])

raise SystemExit(summary())
