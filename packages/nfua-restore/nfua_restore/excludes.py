"""What a restore point leaves out, and what a restore leaves as it is. Standard library only.

Rules are rsync patterns anchored at the system's root ("/home/*" = everything inside /home, the folder
itself is kept so mount points stay). rsync never deletes an excluded path on the receiving side, so a
path that is left out of a point is also never touched by a restore. Points never cross into another
file system (rsync -x): other drives, network shares, /boot/efi and the virtual file systems are never
part of a point whatever this list says."""

# never in a point (and so never changed by a restore)
LEFT_OUT = (
    ("/home/*", "personal folders"),
    ("/root/.cache/*", "the administrator's cache"),
    ("/dev/*", "virtual file system"), ("/proc/*", "virtual file system"), ("/sys/*", "virtual file system"),
    ("/run/*", "virtual file system"), ("/tmp/*", "temporary files"), ("/var/tmp/*", "temporary files"),
    ("/mnt/*", "mounted drives"), ("/media/*", "mounted drives"), ("/lost+found", "file system repair folder"),
    ("/swapfile", "swap file"), ("/swap.img", "swap file"),
    ("/var/log/*", "logs (kept so you can see what happened)"),
    ("/var/crash/*", "crash reports"), ("/var/lib/systemd/coredump/*", "crash dumps"),
    ("/var/cache/apt/archives/*.deb", "downloaded package files"),
    ("/var/cache/apt/archives/partial/*", "downloaded package files"),
    ("/var/lib/apt/lists/*", "package lists (read again by Check for updates)"),
    ("/var/lib/nfua-restore/*", "the restore points themselves"),
    ("/var/lib/nfua-install/rollback/*", "App Installer's own update undo store"),
    ("/var/lib/docker/*", "container data"), ("/var/lib/containers/*", "container data"),
    ("/var/lib/snapd/cache/*", "snap cache"), ("/var/lib/flatpak/repo/tmp/*", "Flatpak cache"),
    ("/var/metrics/*", "system metrics (user-writable)"),
    ("/var/lib/samba/usershares/*", "Samba user shares"),
    ("/var/mail/*", "user mail spools"), ("/var/spool/mail/*", "user mail spools"),
    ("/boot/efi/*", "EFI system partition (shared with other systems)"),
)

# in a point, but a restore keeps the current copy: the restore system itself (so it can always undo),
# and the boot loader parts that must match the EFI system partition, which a restore never changes
KEPT_ON_RESTORE = (
    ("/etc/nfua-restore/*", "restore point settings"),
    ("/usr/local/libexec/nfua-restore/*", "the restore helper"),
    ("/usr/libexec/nfua/nfua-restore/*", "the restore helper"),                 # the NFUA OS package's copy
    ("/usr/share/dbus-1/system-services/io.github.nfuaos.Restore1.service", "the restore helper"),
    ("/etc/dbus-1/system.d/io.github.nfuaos.Restore1.conf", "the restore helper"),
    ("/usr/share/dbus-1/system.d/io.github.nfuaos.Restore1.conf", "the restore helper"),
    ("/usr/share/polkit-1/actions/io.github.nfuaos.restore.policy", "the restore helper"),
    ("/etc/systemd/system/nfua-restore-*", "the restore helper's units"),
    ("/etc/systemd/system/*.wants/nfua-restore-*", "the restore helper's units"),
    ("/usr/lib/systemd/system/nfua-restore-*", "the restore helper's units"),
    ("/etc/apt/apt.conf.d/80nfua-restore", "automatic points before package changes"),
    ("/boot/grub/grubenv", "boot loader: saved choice and one-time boot entry"),
    ("/boot/grub/x86_64-efi/*", "boot loader modules (match the EFI system partition)"),
    ("/boot/grub/i386-pc/*", "boot loader modules"),
    ("/boot/grub/fonts/*", "boot loader fonts"), ("/boot/grub/locale/*", "boot loader languages"),
)


def swap_files(swaps_text):
    """File-type swap areas from /proc/swaps (absolute paths)."""
    out = []
    for line in (swaps_text or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "file" and parts[0].startswith("/"):
            out.append(parts[0].replace("\\040", " "))
    return out


def _escape(p):
    for c in "*?[\\":
        p = p.replace(c, "\\" + c)
    return p


def create_rules(extra=(), swaps=()):
    rules = [r for r, _w in LEFT_OUT]
    rules += [_escape(s) for s in swaps if s not in ("/swapfile", "/swap.img")]
    rules += [_escape("/" + p.strip("/")) + "/*" for p in extra]
    return rules


def restore_rules(extra=(), swaps=()):
    return create_rules(extra, swaps) + [r for r, _w in KEPT_ON_RESTORE]


def args(rules):
    return ["--exclude=" + r for r in rules]


def boot_archive_excludes():
    """Patterns excluded when archiving a separate /boot partition."""
    return ["/efi", "/efi/*", "/lost+found"]


def boot_restore_excludes():
    """Patterns excluded when restoring an archived separate /boot partition."""
    rules = boot_archive_excludes()
    for pat, _w in KEPT_ON_RESTORE:
        if pat.startswith("/boot/"):
            rules.append(pat[len("/boot"):])
    return rules


def static_skip_dirs():
    """Directory prefixes already excluded by LEFT_OUT (used to prune root scans)."""
    out = set()
    for pat, _w in LEFT_OUT:
        if pat.endswith("/*") and not any(c in pat[:-2] for c in "*?["):
            out.add(pat[:-2])
    return out


def describe():
    """For the wizard and --scan: what a restore never changes."""
    seen, out = set(), []
    for _r, w in LEFT_OUT + KEPT_ON_RESTORE:
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out
