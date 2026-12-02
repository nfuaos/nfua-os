"""R7 (WinBoat prerequisite detection & catalog) + R8 (DaVinci Resolve Free & Studio Pro Tools setup
& Helper 1.3 InstallResolve on a private D-Bus in a fake root). Zero real sudo, zero network,
zero changes to real /opt/resolve or real /usr."""

import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
from nfua_common.testing import require_harness  # noqa: E402
require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

import busfix  # noqa: E402
import fixture  # noqa: E402

from nfua_install import client, names, resolve_setup, winboat  # noqa: E402

t = Checks("r7-r8-pro")
W = tempfile.mkdtemp(prefix="nfua-install-r7r8-")
fx = fixture.build(W)
fx.apply_env()
for k in [k for k in os.environ if k.startswith("CLAUDE")]:
    del os.environ[k]
bus = busfix.start(fx)
os.environ["NFUA_INSTALL_BUS_ADDRESS"] = bus.address


def _make_zip(path, members):
    """Create a zip archive from [(name, bytes, optional_mode), ...]."""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in members:
            name, data = item[0], item[1]
            info = zipfile.ZipInfo(name)
            if len(item) > 2 and item[2] is not None:
                info.external_attr = item[2] << 16
            zf.writestr(info, data)
    return path


try:
    # ================================================================ R7: WinBoat prerequisite detection
    fake_kvm = os.path.join(W, "dev_kvm")
    open(fake_kvm, "w").close()
    cpu_vmx = os.path.join(W, "cpu_vmx")
    with open(cpu_vmx, "w") as f:
        f.write("processor\t: 0\nflags\t\t: fpu vme vmx sse2\n")
    cpu_novirt = os.path.join(W, "cpu_novirt")
    with open(cpu_novirt, "w") as f:
        f.write("processor\t: 0\nflags\t\t: fpu vme sse2\n")

    # (1) All ready with Docker + FreeRDP 3 + KVM + docker group + 64 GB free
    st_ok = winboat.check_prereqs(
        installed={"freerdp3-x11": {}, "docker.io": {}, "docker-compose-v2": {}},
        root=fx.root, proc_cpuinfo=cpu_vmx, dev_kvm=fake_kvm,
        which=lambda _b: None, groups={"docker"}, free_bytes=64 * (1024 ** 3), home=fx.home,
    )
    t.eq((st_ok["ready"], st_ok["kvm_status"], st_ok["container_engine"], st_ok["missing_apt"],
          st_ok["needs_relogin"], st_ok["disk_ok"]),
         (True, "ok", "docker", [], False, True),
         "R7: all prerequisites ready with native Docker + FreeRDP 3 + KVM", st_ok)

    # (2) All ready with native Podman + xfreerdp3
    st_pod = winboat.check_prereqs(
        installed={"podman": {}},
        root=fx.root, proc_cpuinfo=cpu_vmx, dev_kvm=fake_kvm,
        which=lambda b: "/usr/bin/xfreerdp3" if b == "xfreerdp3" else None,
        groups=set(), free_bytes=40 * (1024 ** 3), home=fx.home,
    )
    t.eq((st_pod["ready"], st_pod["container_engine"], st_pod["freerdp3_ok"], st_pod["missing_apt"],
          st_pod["needs_relogin"]),
         (True, "podman", True, [], False),
         "R7: native Podman + xfreerdp3 satisfies prerequisites without docker relogin", st_pod)

    # (3) KVM off in BIOS (CPU has vmx, /dev/kvm absent) + missing APT prereqs + low disk
    st_miss = winboat.check_prereqs(
        installed={}, root=fx.root, proc_cpuinfo=cpu_vmx, dev_kvm=os.path.join(W, "no_kvm"),
        which=lambda _b: None, groups=set(), free_bytes=16 * (1024 ** 3), home=fx.home,
    )
    t.eq((st_miss["ready"], st_miss["kvm_status"], st_miss["missing_apt"], st_miss["needs_relogin"],
          st_miss["disk_ok"]),
         (False, "bios_disabled", ["freerdp3-x11", "docker.io", "docker-compose-v2"], True, False),
         "R7: missing KVM/FreeRDP3/Docker + low disk reported cleanly", st_miss)
    t.ok("BIOS/UEFI" in st_miss["guidance"] and "sign out" in st_miss["guidance"].lower(),
         "R7: guidance explains BIOS virtualization and container group relogin", st_miss["guidance"])

    # (4) CPU without virtualization extensions
    st_nocpu = winboat.check_prereqs(
        installed={}, root=fx.root, proc_cpuinfo=cpu_novirt, dev_kvm=os.path.join(W, "no_kvm"),
        which=lambda _b: None, groups=set(), free_bytes=50 * (1024 ** 3), home=fx.home,
    )
    t.eq(st_nocpu["kvm_status"], "no_cpu_virt", "R7: detects missing CPU VT-x/SVM extensions")

    # (5) Docker Desktop flagged as unsupported
    st_dd = winboat.check_prereqs(
        installed={"freerdp3-x11": {}, "docker-desktop": {}},
        root=fx.root, proc_cpuinfo=cpu_vmx, dev_kvm=fake_kvm,
        which=lambda b: "/usr/bin/docker" if b == "docker" else None,
        groups={"docker"}, free_bytes=50 * (1024 ** 3), home=fx.home,
    )
    t.eq((st_dd["docker_desktop_detected"], st_dd["container_ok"]), (True, False),
         "R7: Docker Desktop flagged as unsupported", st_dd)
    t.ok("Docker Desktop is not supported" in st_dd["guidance"], "R7: Docker Desktop guidance shown")
    t.ok("Windows" not in winboat.CARD_NOTE and "Microsoft" not in winboat.CARD_NOTE,
         "R7: WinBoat card note is brand-check clean")

    # ================================================================ R8: GPU vendor & OpenCL ICD detection
    drm_nv = os.path.join(W, "drm_nv")
    os.makedirs(os.path.join(drm_nv, "card0", "device"))
    open(os.path.join(drm_nv, "card0", "device", "vendor"), "w").write("0x8086\n")
    os.makedirs(os.path.join(drm_nv, "card1", "device"))
    open(os.path.join(drm_nv, "card1", "device", "vendor"), "w").write("0x10de\n")
    t.eq(resolve_setup.detect_gpu_vendor(sys_drm=drm_nv), "nvidia", "R8: hybrid Intel+NVIDIA prefers NVIDIA")
    t.eq(resolve_setup.detect_gpu_vendor(pci_vendors=["0x1002"]), "amd", "R8: AMD vendor 0x1002 detected")
    t.eq(resolve_setup.detect_gpu_vendor(pci_vendors=["0x8086"]), "intel", "R8: Intel vendor 0x8086 detected")
    t.eq(resolve_setup.detect_gpu_vendor(pci_vendors=[]), None, "R8: unknown GPU returns None")

    deps_nv = resolve_setup.required_packages(gpu_vendor="nvidia", installed={"libapr1t64": {}, "libfuse2t64": {}})
    t.eq(deps_nv["opencl_icd"], "nvidia-opencl-icd", "R8: NVIDIA maps to nvidia-opencl-icd")
    t.eq(deps_nv["missing"], ["libaprutil1t64", "libxcb-cursor0", "libxcb-xinerama0",
                              "ocl-icd-libopencl1", "nvidia-opencl-icd"],
         "R8: computes exact missing Ubuntu 26.04 runtime + OpenCL packages", deps_nv)
    t.eq(resolve_setup.required_packages(gpu_vendor="amd", installed={})["opencl_icd"], "mesa-opencl-icd",
         "R8: AMD maps to mesa-opencl-icd")
    t.eq(resolve_setup.required_packages(gpu_vendor="intel", installed={})["opencl_icd"], "intel-opencl-icd",
         "R8: Intel maps to intel-opencl-icd")

    # ================================================================ R8: Zip inspection, edition detect & zip-slip
    fake_run_body = (
        "#!/bin/sh\n"
        "set -e\n"
        "R=\"${NFUA_INSTALL_ROOT:-}\"\n"
        "mkdir -p \"$R/opt/resolve/bin\" \"$R/opt/resolve/libs\" \"$R/usr/share/applications\"\n"
        "printf '#!/bin/sh\\necho resolve\\n' > \"$R/opt/resolve/bin/resolve\"\n"
        "chmod +x \"$R/opt/resolve/bin/resolve\"\n"
        "printf 'args=%s skip=%s\\n' \"$*\" \"${SKIP_PACKAGE_CHECK:-}\" > \"$R/opt/resolve/install-args.txt\"\n"
        "touch \"$R/opt/resolve/libs/libglib-2.0.so.0\" \"$R/opt/resolve/libs/libgio-2.0.so.0\" "
        "\"$R/opt/resolve/libs/libgmodule-2.0.so.0\" \"$R/opt/resolve/libs/libgobject-2.0.so.0\" "
        "\"$R/opt/resolve/libs/libkeep.so.1\"\n"
        "cat > \"$R/usr/share/applications/com.blackmagicdesign.resolve.desktop\" <<'EOF'\n"
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=DaVinci Resolve Studio\n"
        "Exec=/opt/resolve/bin/resolve %u\n"
        "EOF\n"
        "echo 'Fake Blackmagic installer completed'\n"
    ).encode("utf-8")

    free_zip = _make_zip(
        os.path.join(W, "DaVinci_Resolve_19.1.4_Linux.zip"),
        [("DaVinci_Resolve_19.1.4_Linux.run", fake_run_body), ("Linux_Installation_Instructions.pdf", b"%PDF-1.4")],
    )
    studio_zip = _make_zip(
        os.path.join(W, "DaVinci_Resolve_Studio_19.1.4_Linux.zip"),
        [("DaVinci_Resolve_Studio_19.1.4_Linux.run", fake_run_body)],
    )
    meta_free = resolve_setup.inspect_zip(free_zip)
    t.eq((meta_free["edition"], meta_free["version"], meta_free["run_name"]),
         ("Free", "19.1.4", "DaVinci_Resolve_19.1.4_Linux.run"), "R8: Free edition auto-detected from zip")
    meta_studio = resolve_setup.inspect_zip(studio_zip)
    t.eq((meta_studio["edition"], meta_studio["version"], meta_studio["run_name"]),
         ("Studio", "19.1.4", "DaVinci_Resolve_Studio_19.1.4_Linux.run"), "R8: Studio edition auto-detected from zip")

    # Zip-slip, absolute path, symlink, and non-resolve zips all refused
    slip_zip = _make_zip(os.path.join(W, "slip.zip"),
                         [("../../evil.sh", b"bad"), ("DaVinci_Resolve_19.1.4_Linux.run", fake_run_body)])
    abs_zip = _make_zip(os.path.join(W, "abs.zip"),
                        [("/etc/passwd", b"bad"), ("DaVinci_Resolve_19.1.4_Linux.run", fake_run_body)])
    sym_zip = _make_zip(os.path.join(W, "sym.zip"),
                        [("link", b"/etc/passwd", stat.S_IFLNK | 0o777),
                         ("DaVinci_Resolve_19.1.4_Linux.run", fake_run_body)])
    norun_zip = _make_zip(os.path.join(W, "norun.zip"), [("readme.txt", b"hello")])
    for zpath, want_msg, label in (
        (slip_zip, "path traversal", "zip-slip traversal refused"),
        (abs_zip, "absolute archive path", "absolute archive path refused"),
        (sym_zip, "symbolic link", "symlink inside zip refused"),
        (norun_zip, "no official", "zip without DaVinci .run refused"),
    ):
        try:
            resolve_setup.inspect_zip(zpath)
            t.ok(False, "R8: " + label)
        except resolve_setup.Problem as e:
            t.ok(want_msg in str(e), "R8: " + label, str(e))

    # Safe extraction
    ext = resolve_setup.extract_installer(studio_zip, dest_dir=os.path.join(W, "stage"))
    t.eq(ext["sha256"], hashlib.sha256(fake_run_body).hexdigest(), "R8: extracted .run SHA-256 matches")
    t.eq(oct(os.stat(ext["staging_dir"]).st_mode & 0o777), "0o700", "R8: staging dir is private 0o700")
    t.eq(oct(os.stat(ext["path"]).st_mode & 0o777), "0o700", "R8: extracted .run is executable 0o700")

    # ================================================================ R8: Standalone libs fix & desktop entry unit tests
    libs_test = os.path.join(W, "fake_libs")
    os.makedirs(libs_test)
    for nm in ("libglib-2.0.so.0", "libgio-2.0.so.0", "libgmodule-2.0.so.0", "libgobject-2.0.so.0", "libother.so.1"):
        open(os.path.join(libs_test, nm), "w").close()
    res_fix = resolve_setup.disable_conflicting_libs(libs_test)
    t.eq(sorted(res_fix["moved"]),
         ["libgio-2.0.so.0", "libglib-2.0.so.0", "libgmodule-2.0.so.0", "libgobject-2.0.so.0"],
         "R8: moves all 4 Ubuntu 26.04 conflicting GLib/GIO libs into _disabled/")
    t.ok(os.path.isfile(os.path.join(libs_test, "libother.so.1")), "R8: non-conflicting lib untouched")
    t.eq(resolve_setup.disable_conflicting_libs(libs_test)["moved"], [], "R8: libs fix is idempotent")

    desk_plain = os.path.join(W, "plain.desktop")
    with open(desk_plain, "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=DaVinci Resolve\nExec=/opt/resolve/bin/resolve %u\n")
    d1 = resolve_setup.ensure_desktop_entry(desk_plain)
    txt1 = open(desk_plain).read()
    t.ok(d1["updated"] and d1["hidpi_added"] and "StartupWMClass=resolve" in txt1 and
         "Exec=env QT_AUTO_SCREEN_SCALE_FACTOR=1 /opt/resolve/bin/resolve %u" in txt1,
         "R8: plain desktop entry gets StartupWMClass=resolve and HiDPI flag", txt1)

    desk_custom = os.path.join(W, "custom.desktop")
    with open(desk_custom, "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=DaVinci Resolve\n"
                "Exec=env QT_DEVICE_PIXEL_RATIO=2 /opt/resolve/bin/resolve %u\nStartupWMClass=resolve\n")
    d2 = resolve_setup.ensure_desktop_entry(desk_custom)
    t.eq((d2["updated"], d2["hidpi_added"]), (False, False),
         "R8: existing custom HiDPI Exec + StartupWMClass left untouched")

    # P1 #3: symlink refusal in resolve_setup.disable_conflicting_libs & ensure_desktop_entry
    sym_libs_target = os.path.join(W, "sym_target_dir")
    os.makedirs(sym_libs_target)
    sym_libs_link = os.path.join(W, "sym_libs_link")
    os.symlink(sym_libs_target, sym_libs_link)
    try:
        resolve_setup.disable_conflicting_libs(sym_libs_link)
        t.ok(False, "P1-3: disable_conflicting_libs should refuse symlink libs_dir")
    except resolve_setup.Problem as e:
        t.ok("symlink" in str(e), "P1-3: disable_conflicting_libs refuses symlink libs_dir", str(e))

    libs_bad_dis = os.path.join(W, "libs_bad_dis")
    os.makedirs(libs_bad_dis)
    open(os.path.join(libs_bad_dis, "libglib-2.0.so.0"), "w").close()
    os.symlink(sym_libs_target, os.path.join(libs_bad_dis, "_disabled"))
    try:
        resolve_setup.disable_conflicting_libs(libs_bad_dis)
        t.ok(False, "P1-3: disable_conflicting_libs should refuse symlink _disabled")
    except resolve_setup.Problem as e:
        t.ok("symlink" in str(e), "P1-3: disable_conflicting_libs refuses symlink _disabled", str(e))

    sym_desk = os.path.join(W, "sym.desktop")
    os.symlink(desk_plain, sym_desk)
    try:
        resolve_setup.ensure_desktop_entry(sym_desk)
        t.ok(False, "P1-3: ensure_desktop_entry should refuse symlink desktop file")
    except resolve_setup.Problem as e:
        t.ok("symlink" in str(e), "P1-3: ensure_desktop_entry refuses symlink desktop file", str(e))

    sym_dir_link = os.path.join(W, "sym_apps_dir")
    os.symlink(W, sym_dir_link)
    try:
        resolve_setup.ensure_desktop_entry(os.path.join(sym_dir_link, "plain.desktop"))
        t.ok(False, "P1-3: ensure_desktop_entry should refuse symlink parent dir")
    except resolve_setup.Problem as e:
        t.ok("symlink" in str(e), "P1-3: ensure_desktop_entry refuses symlink parent dir", str(e))

    # ================================================================ R8: Helper 1.3 InstallResolve over private D-Bus
    c = client.Client(bus.address)
    info = c.info()
    t.ok("InstallResolve" in info["methods"] and info["version"] == "1.3",
         "R8: Helper 1.3 exposes InstallResolve method", info)

    # Refusals BEFORE polkit
    pol_n = len(bus.polkit_calls())
    for bad_req, label in (
        ({"installer": "relative.run", "sha256": "0" * 64}, "relative installer path"),
        ({"installer": "/tmp/evil.run", "sha256": "0" * 64}, "non-official installer filename"),
        ({"installer": ext["path"], "sha256": "bad"}, "malformed sha256"),
    ):
        try:
            c.job("InstallResolve", bad_req)
            t.ok(False, "R8 helper refused: " + label)
        except client.ServiceError as e:
            t.eq(e.kind, "Invalid", "R8 helper refused before polkit: " + label, e.message)
    t.eq(len(bus.polkit_calls()), pol_n, "R8: refused requests never prompted polkit")

    # Automation session refused BEFORE polkit
    auto_code = (
        "import sys; sys.path.insert(0, %r); from nfua_install import client\n"
        "try:\n"
        "    client.Client(%r).job('InstallResolve', {'installer': %r, 'sha256': %r})\n"
        "    print('UNEXPECTED')\n"
        "except client.ServiceError as e:\n"
        "    print(e.kind)\n"
    ) % (REPO, bus.address, ext["path"], ext["sha256"])
    ar = subprocess.run([sys.executable, "-c", auto_code], capture_output=True, text=True,
                        env=fx.env(CLAUDECODE="1", NFUA_INSTALL_BUS_ADDRESS=bus.address), timeout=30)
    t.eq(ar.stdout.strip(), "AutomationSession", "R8: InstallResolve refused from automation session", ar.stdout + ar.stderr)
    t.eq(len(bus.polkit_calls()), pol_n, "R8: automation refusal never prompted polkit")

    # Successful InstallResolve in fake root
    prog, lines = [], []
    res = c.job("InstallResolve", {"installer": ext["path"], "sha256": ext["sha256"]},
                on_progress=lambda *a: prog.append(a), on_output=lines.append)
    t.ok(res["ok"] and res["rc"] == 0, "R8: InstallResolve succeeded in fake root", res)
    t.eq(sorted(res["disabled_libs"]),
         ["libgio-2.0.so.0", "libglib-2.0.so.0", "libgmodule-2.0.so.0", "libgobject-2.0.so.0"],
         "R8: helper moved all 4 conflicting libs into fake /opt/resolve/libs/_disabled/")
    t.eq(res["desktop_updated"], True, "R8: helper updated Resolve desktop entry")
    args_txt = open(fx.root + "/opt/resolve/install-args.txt").read()
    t.ok("args=-i -y" in args_txt and "skip=1" in args_txt,
         "R8: Blackmagic installer ran with SKIP_PACKAGE_CHECK=1 and -i -y", args_txt)
    t.ok(os.path.isfile(fx.root + "/opt/resolve/libs/libkeep.so.1"), "R8: non-conflicting lib kept in fake root")
    t.ok(not os.path.exists(fx.root + "/opt/resolve/libs/libglib-2.0.so.0"),
         "R8: libglib-2.0.so.0 removed from active libs dir")
    t.ok(os.path.isfile(fx.root + "/opt/resolve/libs/_disabled/libglib-2.0.so.0"),
         "R8: libglib-2.0.so.0 present in _disabled/")
    desk_txt = open(fx.root + "/usr/share/applications/com.blackmagicdesign.resolve.desktop").read()
    t.ok("StartupWMClass=resolve" in desk_txt and "QT_AUTO_SCREEN_SCALE_FACTOR=1" in desk_txt,
         "R8: fake root desktop entry has StartupWMClass=resolve and HiDPI flag", desk_txt)
    staging_left = os.listdir(fx.root + "/var/lib/nfua-install/staging") if os.path.isdir(
        fx.root + "/var/lib/nfua-install/staging") else []
    t.eq(staging_left, [], "R8: staged .run file cleaned up after install", staging_left)

    # Status after fake-root install
    st_after = resolve_setup.status(root=fx.root, installed={})
    t.eq((st_after["installed"], st_after["edition"], st_after["libs_fixed"],
          st_after["desktop"]["startup_wm_class"], st_after["desktop"]["has_hidpi"]),
         (True, "Studio", True, "resolve", True),
         "R8: status() reflects installed Studio edition, clean libs, and patched desktop entry", st_after)

    # CLI read-only checks (--resolve & --winboat)
    r_res = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--resolve", studio_zip, "--json"],
                           capture_output=True, text=True, env=fx.env(), timeout=60)
    d_res = json.loads(r_res.stdout)
    t.ok(r_res.returncode == 0 and d_res["archive"]["edition"] == "Studio" and d_res["status"]["installed"] is True,
         "R8: CLI --resolve <zip> --json returns plan + detected edition", d_res)
    r_wb = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--winboat", "--json"],
                          capture_output=True, text=True, env=fx.env(), timeout=60)
    d_wb = json.loads(r_wb.stdout)
    t.ok(r_wb.returncode == 0 and "kvm_status" in d_wb and "missing_apt" in d_wb,
         "R7: CLI --winboat --json returns prerequisite status", d_wb)

    # P1 #3: Helper refuses symlink /opt/resolve/libs, symlink _disabled, symlink desktop file,
    # and ignores unrelated *resolve*.desktop whose Exec does not point to /opt/resolve/bin/resolve
    sys.path.insert(1, os.path.join(REPO, "service"))
    import install_helper as ih  # noqa: E402
    svc_fake = os.path.join(W, "svc_sym_root")
    os.makedirs(svc_fake + "/opt/resolve")
    os.makedirs(svc_fake + "/tmp_escape")
    os.symlink(svc_fake + "/tmp_escape", svc_fake + "/opt/resolve/libs")
    os.makedirs(svc_fake + "/usr/share/applications")
    unrelated = svc_fake + "/usr/share/applications/dns-resolve.desktop"
    with open(unrelated, "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=DNS Resolver\nExec=/usr/bin/dns-resolve\n")
    svc_obj = ih.Service(None, None, root=svc_fake)
    try:
        svc_obj._disable_resolve_libs()
        t.ok(False, "P1-3: helper _disable_resolve_libs should refuse symlink libs dir")
    except ih.Failure as e:
        t.eq(e.kind, "Invalid", "P1-3: helper _disable_resolve_libs refuses symlink libs dir", e.message)
    t.eq(svc_obj._fix_resolve_desktop(), (False, None),
         "P1-3: helper _fix_resolve_desktop ignores unrelated *resolve*.desktop")
    t.ok("StartupWMClass=resolve" not in open(unrelated).read(),
         "P1-3: unrelated *resolve*.desktop left completely untouched")
    os.symlink(unrelated, svc_fake + "/usr/share/applications/com.blackmagicdesign.resolve.desktop")
    try:
        svc_obj._fix_resolve_desktop()
        t.ok(False, "P1-3: helper _fix_resolve_desktop should refuse symlink desktop entry")
    except ih.Failure as e:
        t.eq(e.kind, "Invalid", "P1-3: helper _fix_resolve_desktop refuses symlink desktop entry", e.message)
finally:
    bus.stop()
    fixture.remove(W)
sys.exit(t.finish())
