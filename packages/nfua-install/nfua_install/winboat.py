"""WinBoat prerequisite detection and installation planning (R7).

Checks KVM / BIOS virtualization, FreeRDP 3, native container engine (docker.io + docker-compose-v2
or podman; never Docker Desktop), container group membership, and free disk space without spawning
extra apt-cache calls (reuses the caller's installed package map when supplied).

No OS image is bundled or redistributed: WinBoat manages VM setup itself.
"""

import grp
import os
import shutil

from nfua_install import aptread

CARD_NOTE = (
    "Run desktop PC apps in seamless OS-level windows via a local VM. "
    "Requires BIOS virtualization (KVM), 32+ GB free disk, and a quick sign-out/in for container group permissions."
)
MIN_FREE_GB = 32
FREERDP_PKGS = ("freerdp3-x11", "freerdp3-wayland")
FREERDP_BINS = ("xfreerdp3", "wlfreerdp3")
FREERDP_INSTALL_PKG = "freerdp3-x11"
DOCKER_PKGS = ("docker.io", "docker-compose-v2")
DOCKER_COMPOSE_PKGS = ("docker-compose-v2", "docker-compose-plugin")
PODMAN_PKGS = ("podman",)


def _cpu_has_virt(proc_cpuinfo="/proc/cpuinfo"):
    """True when /proc/cpuinfo reports Intel VT-x (vmx) or AMD-V (svm)."""
    try:
        with open(proc_cpuinfo, encoding="utf-8", errors="replace") as f:
            for line in f:
                low = line.lower()
                if low.startswith("flags"):
                    tokens = set(low.split(":", 1)[-1].split())
                    if "vmx" in tokens or "svm" in tokens:
                        return True
        return False
    except OSError:
        return None


def _user_groups():
    """Return set of group names for the current process."""
    names = set()
    try:
        gids = set(os.getgroups())
        gids.add(os.getgid())
        for gid in gids:
            try:
                names.add(grp.getgrgid(gid).gr_name)
            except KeyError:
                pass
    except OSError:
        pass
    return names


def _free_bytes(path):
    try:
        st = os.statvfs(path)
        return st.f_bavail * st.f_frsize
    except OSError:
        return None


def check_prereqs(installed=None, root=None, proc_cpuinfo=None, dev_kvm=None,
                  which=None, groups=None, free_bytes=None, home=None):
    """Inspect host prerequisites for WinBoat (read-only, zero network, zero apt-cache calls).

    Returns a dict describing KVM, FreeRDP 3, native container engine (Docker or Podman; never
    Docker Desktop), docker group membership, free disk space, missing APT packages, and guidance.
    """
    r = aptread.root() if root is None else root
    inst = aptread.installed() if installed is None else installed
    which_fn = shutil.which if which is None else which
    h = os.path.expanduser("~") if home is None else home

    kvm_path = dev_kvm if dev_kvm is not None else (r + "/dev/kvm")
    cpuinfo_path = proc_cpuinfo if proc_cpuinfo is not None else "/proc/cpuinfo"
    kvm_exists = os.path.exists(kvm_path)
    cpu_virt = _cpu_has_virt(cpuinfo_path)
    if kvm_exists:
        kvm_status = "ok"
    elif cpu_virt is False:
        kvm_status = "no_cpu_virt"
    else:
        kvm_status = "bios_disabled"

    freerdp3_ok = (
        any(p in inst for p in FREERDP_PKGS)
        or any(bool(which_fn(b)) for b in FREERDP_BINS)
    )

    docker_desktop = (
        "docker-desktop" in inst
        or bool(which_fn("docker-desktop"))
        or os.path.isdir(os.path.join(h, ".docker", "desktop"))
    )

    has_podman = ("podman" in inst) or bool(which_fn("podman"))
    has_docker = ("docker.io" in inst) or ("docker-ce" in inst) or bool(which_fn("docker"))
    has_compose = (
        any(p in inst for p in DOCKER_COMPOSE_PKGS)
        or os.path.isfile(r + "/usr/libexec/docker/cli-plugins/docker-compose")
        or os.path.isfile(r + "/usr/lib/docker/cli-plugins/docker-compose")
    )

    missing_apt = []
    if not freerdp3_ok:
        missing_apt.append(FREERDP_INSTALL_PKG)

    if has_docker and has_compose and not docker_desktop:
        container_engine = "docker"
        container_ok = True
    elif has_podman and not docker_desktop:
        container_engine = "podman"
        container_ok = True
    elif has_docker and not docker_desktop:
        container_engine = "docker"
        container_ok = False
        missing_apt.append("docker-compose-v2")
    elif has_podman and docker_desktop:
        container_engine = "podman"
        container_ok = True
    else:
        container_engine = None
        container_ok = False
        if "docker.io" not in inst and "docker-ce" not in inst:
            missing_apt.append("docker.io")
        if not has_compose:
            missing_apt.append("docker-compose-v2")

    grp_set = _user_groups() if groups is None else set(groups)
    needs_relogin = (container_engine == "docker" or "docker.io" in missing_apt) and ("docker" not in grp_set)

    fb = _free_bytes(h) if free_bytes is None else free_bytes
    free_gb = round(fb / (1024 ** 3), 1) if fb is not None else None
    disk_ok = True if free_gb is None else (free_gb >= MIN_FREE_GB)

    summary = []
    if kvm_status == "ok":
        summary.append("KVM virtualization: ready (/dev/kvm)")
    elif kvm_status == "no_cpu_virt":
        summary.append("KVM virtualization: CPU virtualization extensions (VT-x / SVM) not detected")
    else:
        summary.append("KVM virtualization: off in BIOS/UEFI (/dev/kvm missing — enable Intel VT-x or AMD SVM)")

    summary.append("FreeRDP 3: installed" if freerdp3_ok else "FreeRDP 3: missing (will install freerdp3-x11)")

    if container_ok:
        summary.append("Container engine: native %s ready" % container_engine)
    elif docker_desktop:
        summary.append("Container engine: Docker Desktop detected (unsupported; needs native docker.io + docker-compose-v2 or podman)")
    elif has_docker and not has_compose:
        summary.append("Container engine: Docker found, missing docker-compose-v2 (will install)")
    else:
        summary.append("Container engine: missing (will install docker.io + docker-compose-v2)")

    if free_gb is not None:
        summary.append("Free disk space: %.1f GB (%s)" % (free_gb, "OK" if disk_ok else "32+ GB recommended"))

    guidance_parts = []
    if kvm_status != "ok":
        guidance_parts.append(
            "Enable hardware virtualization (Intel VT-x / AMD SVM) in your BIOS/UEFI settings so KVM (/dev/kvm) is available."
        )
    if docker_desktop:
        guidance_parts.append(
            "Docker Desktop is not supported by WinBoat. Use native docker.io + docker-compose-v2 or podman instead."
        )
    if needs_relogin:
        guidance_parts.append(
            "After installing, sign out and back in so your account's container (docker) group permissions apply."
        )
    if not disk_ok and free_gb is not None:
        guidance_parts.append(
            "At least %d GB of free disk space is recommended for the local VM (currently %.1f GB free)."
            % (MIN_FREE_GB, free_gb)
        )

    return {
        "kvm_ready": kvm_exists,
        "cpu_virt": cpu_virt,
        "kvm_status": kvm_status,
        "freerdp3_ok": freerdp3_ok,
        "container_ok": container_ok,
        "container_engine": container_engine,
        "docker_desktop_detected": docker_desktop,
        "needs_relogin": needs_relogin,
        "disk_ok": disk_ok,
        "free_gb": free_gb,
        "missing_apt": missing_apt,
        "ready": bool(kvm_exists and freerdp3_ok and container_ok),
        "summary_lines": summary,
        "guidance": " ".join(guidance_parts),
    }
