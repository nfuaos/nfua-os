#!/bin/bash
# Install test (slow, needs the built ISO): [FIRMWARE] [--disk-gb N]
# FIRMWARE = uefi | secureboot | bios (default uefi); --disk-gb N defaults to 40 (20+ supported).
#   1 boot the ISO with a fresh throwaway disk, the installer opens by itself
#     (nfua.test=install) and is driven by QMP keys/clicks sent into the VM
#   2 boot the installed disk alone (the login screen must come up)
#   3 boot the ISO again with that disk (nfua.test=inspect) and check the installed layout
# Test account inside the throwaway VM only: "Test User" / login testu.
set -u
fw="uefi"
disk_gb="${NFUA_INSTALL_DISK_GB:-40}"
while [ $# -gt 0 ]; do
    case "$1" in
        --disk-gb)
            disk_gb="${2:-}"
            shift 2 || { echo "tests/install.sh: --disk-gb needs a number" >&2; exit 2; } ;;
        --disk-gb=*)
            disk_gb="${1#--disk-gb=}"
            shift ;;
        uefi|secureboot|bios)
            fw="$1"
            shift ;;
        *)
            echo "tests/install.sh: unknown argument '$1' (expected uefi|secureboot|bios or --disk-gb N)" >&2
            exit 2 ;;
    esac
done
here="$(cd "$(dirname "$0")/.." && pwd)"
cd "$here" || exit 1
if [ -z "${NFUA_ISO_BUILD:-}" ] && [ ! -d "$here/build" ]; then
    NFUA_ISO_BUILD="$(getent passwd "$(id -u)" | cut -d: -f6)/.cache/nfua-iso-build"; export NFUA_ISO_BUILD
fi
B="${NFUA_ISO_BUILD:-$here/build}"
run="install-$fw"
D="$B/vm/$run"
pass=0; fail=0
ok()   { echo "ok   $1"; pass=$((pass + 1)); }
bad()  { echo "FAIL $1"; fail=$((fail + 1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
pw="nfua-test"

./nfua-iso qemu --firmware "$fw" --name "$run" --disk-gb "$disk_gb" --memory 6144 --serial-edit \
    --kernel-args " nfua.test=install" --seconds 480 \
    --key 95:alt+n --key 105:alt+n --key 115:alt+n --click 120:655,331 --key 128:alt+n \
    --key "135:'Test User'" --key 140:tab --key 140.5:tab --key 141:tab --key "143:'$pw'" \
    --key 146:tab --key "147:'$pw'" --key 152:alt+n --key 165:alt+i --key 172:alt+i \
    --shots 125,160,170,300,480 > "$D.install.out" 2>&1
check "installer ran (VM up to the end)" "head -1 '$D.install.out' | grep -q \"'ok': True\""
check "no installation error in the installer log" "! strings -a '$D/serial.log' | grep -qE 'Installation failed|Bad main script|ERROR: Job'"
check "the finish step ran" "strings -a '$D/serial.log' | grep -q 'install-step finish'"

./nfua-iso qemu --firmware "$fw" --name "$run" --from-disk --seconds 120 --shots 60,120 > "$D.disk.out" 2>&1
check "installed disk boots (VM up)" "head -1 '$D.disk.out' | grep -q \"'ok': True\""
check "installed disk shows a screen" "python3 -I '$here/tests/blank.py' '$D/disk-shot-120.png'"
if [ "$fw" != bios ]; then
    check "firmware boots the 'NFUA OS' entry" "strings -a '$D/disk-serial.log' | grep -q 'starting Boot[0-9A-F]* \"NFUA OS\"'"
fi

./nfua-iso qemu --firmware "$fw" --name "$run" --reuse-disk --serial-edit \
    --kernel-args " nfua.test=inspect" --seconds 110 --shots 110 > "$D.inspect.out" 2>&1
I="$D/inspect.txt"
strings -a "$D/inspect-serial.log" | sed -n '/== inspect:/,/== inspect done/p' > "$I"
check "inspection finished" "grep -q '== inspect done' '$I'"
check "subvolumes @ @home @log @restore" "[ \"\$(grep -cE 'path @(|home|log|restore)\$' '$I')\" = 4 ]"
check "fstab: / by subvol=@ (name)" "grep -qE '[[:space:]]/[[:space:]]+btrfs[[:space:]]+subvol=@,' '$I'"
check "fstab: no subvolid" "! grep -q 'subvolid=' <(sed -n '/== fstab/,/== grub linux/p' '$I')"
check "fstab: @restore nosuid,nodev" "grep -qE '/var/lib/nfua-restore/snapshots[[:space:]].*nosuid.*nodev' '$I'"
check "fstab: noatime,compress=zstd:1" "grep -q 'noatime,compress=zstd:1' '$I'"
check "GRUB: rootflags=subvol=@" "grep -q 'rootflags=subvol=@ ' '$I'"
check "GRUB distributor NFUA OS" "grep -q \"GRUB_DISTRIBUTOR='NFUA OS'\" '$I'"
check "kernel line: no mitigations=off" "! sed -n '/== grub linux/,/== initramfs/p' '$I' | grep -q 'mitigations=off'"
check "installed initramfs: MODULES=most" "[ \"\$(sed -n '/== initramfs modules/,/(end)/p' '$I' | grep '^MODULES=' | tail -1)\" != MODULES=dep ]"
check "hardware defaults written (nfua-hwsetup)" "sed -n '/== install log/,/(end)/p' '$I' | grep -q '^hardware defaults written'"
check "install log: no warnings" "! sed -n '/== install log/,/(end)/p' '$I' | grep -q '^WARNING'"
check "no live packages left" "! grep -q '^LEFT' '$I'"
check "fresh-install packages (LUKS, Wi-Fi, Safe Graphics X, sound, polkit agent)" "! sed -n '/== fresh-install packages/,/(end)/p' '$I' | grep -q '^MISSING'"
check "polkit agent autostarts in the XFCE session" "sed -n '/== polkit agent/,/(end)/p' '$I' > '$D/polkit.txt'; grep -q 'agent program present' '$D/polkit.txt' && grep -q '^Exec=' '$D/polkit.txt' && ! grep -qE '^Hidden=true|^NotShowIn=.*XFCE' '$D/polkit.txt' && { ! grep -q '^OnlyShowIn=' '$D/polkit.txt' || grep -q '^OnlyShowIn=.*XFCE' '$D/polkit.txt'; }"
check "/usr/local holds no file (only the base layout)" "sed -n '/== usr local files/,/(end)/p' '$I' > '$D/usrlocal.txt'; ! grep -qE '^(FILE|LINK) ' '$D/usrlocal.txt'"
check "live packages purged (nfua-live, nfua-calamares-settings)" "sed -n '/== live packages left/,/(end)/p' '$I' | grep -c '^LEFT' | grep -qx 0"
check "NFUA packages installed (nfua-os-desktop, nfua-keyring, the session, the greeter)" "sed -n '/== nfua packages/,/(end)/p' '$I' > '$D/nfuapkgs.txt'; grep -q '^PKG nfua-os-desktop ' '$D/nfuapkgs.txt' && grep -q '^PKG nfua-keyring ' '$D/nfuapkgs.txt' && grep -q '^PKG nfua-session ' '$D/nfuapkgs.txt' && grep -q '^PKG nfua-greeter ' '$D/nfuapkgs.txt'"
check "NFUA session is the default (the last user-session wins)" "[ \"\$(sed -n '/== lightdm/,/(end)/p' '$I' | grep '^SET user-session=' | tail -1)\" = 'SET user-session=nfua' ]"
check "NFUA login screen is the greeter (the last greeter-session wins)" "[ \"\$(sed -n '/== lightdm/,/(end)/p' '$I' | grep '^SET greeter-session=' | tail -1)\" = 'SET greeter-session=nfua-greeter' ]"
check "session file nfua.desktop (NFUA;XFCE)" "sed -n '/== session file/,/(end)/p' '$I' | grep -q '^DesktopNames=NFUA;XFCE'"
check "Task Manager GPU helper has a real (v2, 20-byte) cap_perfmon after the first boot" "sed -n '/== pmu capability/,/(end)/p' '$I' > '$D/pmu.txt'; grep -q '^xattr bytes: 20' '$D/pmu.txt' && grep -q 'cap_perfmon=ep' '$D/pmu.txt'"
check "sharing services off, first user in sambashare" "sed -n '/== sharing services/,/(end)/p' '$I' > '$D/share.txt'; ! grep -q '^ENABLED' '$D/share.txt' && grep -qE '^sambashare:.*testu' '$D/share.txt'"
check "machine id made" "grep -q 'machine-id chars: 32' '$I'"
check "root account locked" "grep -qE 'root password field starts with: [!*]' '$I'"
check "first user is an administrator" "grep -qE '^sudo:x:27:testu' '$I'"
check "first user in systemd-journal (N-04)" "grep -qE '^systemd-journal:.*testu' '$I'"
check "installed / is root:root 0755 (G-01)" "sed -n '/== root perms/,/(end)/p' '$I' | grep -qx '0:0:755'"
check "AppArmor enabled (G-02)" "sed -n '/== apparmor/,/(end)/p' '$I' > '$D/aa.txt'; grep -qx 'enabled' '$D/aa.txt' && grep -qx 'aa-status: enabled' '$D/aa.txt'"
check "NFUA release apt source enabled & keyring linked (N-01)" "sed -n '/== release apt/,/(end)/p' '$I' > '$D/relapt.txt'; grep -q '^PKG nfua-keyring$' '$D/relapt.txt' && grep -q 'nfuaos-archive-keyring.gpg' '$D/relapt.txt' && grep -q 'nfuaos.gpg -> nfuaos-archive-keyring.gpg' '$D/relapt.txt' && grep -qx 'Enabled: yes' '$D/relapt.txt'"
check "journal ACL present & readable by first user (N-04)" "sed -n '/== journal acl/,/(end)/p' '$I' > '$D/jacl.txt'; grep -qx 'tmpfiles present' '$D/jacl.txt' && grep -q 'group:adm:r-x' '$D/jacl.txt' && ! grep -qE 'No journal files|Permission denied' '$D/jacl.txt'"
check "Flathub system remote configured (G-07)" "sed -n '/== flatpak remotes/,/(end)/p' '$I' | grep -qx 'flathub'"
check "00-keyboard.conf has no empty XkbVariant (G-11)" "! sed -n '/== keyboard xorg/,/(end)/p' '$I' | grep -q 'Option \"XkbVariant\" \"\"'"
check "Samba & Chrony branding neutral (G-12)" "sed -n '/== identity configs/,/(end)/p' '$I' > '$D/idcfg.txt'; grep -q 'NFUA OS' '$D/idcfg.txt' && grep -qx 'nfua-ntp-pools.sources' '$D/idcfg.txt' && ! grep -q 'ubuntu-ntp-pools.sources' '$D/idcfg.txt'"
if [ "$fw" = bios ]; then
    check "BIOS: grub-pc installed" "grep -q '^grub-pc ' '$I'"
else
    check "EFI: grub-efi-amd64 + shim installed" "grep -q '^grub-efi-amd64 ' '$I' && grep -q '^shim-signed ' '$I'"
    check "EFI: exactly one NFUA OS entry" "[ \"\$(grep -c '^Boot[0-9A-F]*\\* NFUA OS' '$I')\" = 1 ]"
    check "EFI: shim fallback path" "grep -q './EFI/BOOT/BOOTX64.EFI' '$I'"
fi
echo "$pass passed, $fail failed"
[ $fail -eq 0 ]
