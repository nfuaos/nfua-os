#!/bin/bash
# Real live Beta 1.2 -> Beta 1.3 upgrade gate inside QEMU (slow, needs Beta 1.2 ISO + Beta 1.3 APT repo):
#   1 (unless --reuse-disk) install Beta 1.2 ISO onto a throwaway qcow2 disk using Beta 1.2 QMP flow
#     (initialPartitioningChoice: none, clicks Erase disk on Partition page)
#   2 serve --apt-dir over 127.0.0.1:<port>, boot Beta 1.2 disk with user-net, switch to VT3
#     (Ctrl+Alt+F3), point the VM's nfuaos.sources at http://10.0.2.2:<port> (with ubuntu.sources
#     pinned at priority 50 so new metapackage dependencies resolve without upgrading base packages),
#     run apt-get update + full-upgrade -y, capture full log to serial, and reboot
#   3 boot the upgraded disk, capture LightDM screen, inspect via VT3 -> serial, and verify Beta 1.3 state
# Test account inside the throwaway VM only: "Test User" / login testu.
set -u
fw="uefi"
iso=""
apt_dir=""
disk_gb="${NFUA_UPGRADE_DISK_GB:-25}"
reuse_disk=0
while [ $# -gt 0 ]; do
    case "$1" in
        --iso)
            iso="${2:-}"
            shift 2 || { echo "tests/upgrade-beta1.2-to-1.3.sh: --iso needs a path" >&2; exit 2; } ;;
        --iso=*)
            iso="${1#--iso=}"; shift ;;
        --apt-dir)
            apt_dir="${2:-}"
            shift 2 || { echo "tests/upgrade-beta1.2-to-1.3.sh: --apt-dir needs a path" >&2; exit 2; } ;;
        --apt-dir=*)
            apt_dir="${1#--apt-dir=}"; shift ;;
        --disk-gb)
            disk_gb="${2:-}"
            shift 2 || { echo "tests/upgrade-beta1.2-to-1.3.sh: --disk-gb needs a number" >&2; exit 2; } ;;
        --disk-gb=*)
            disk_gb="${1#--disk-gb=}"; shift ;;
        --reuse-disk)
            reuse_disk=1; shift ;;
        --firmware)
            fw="${2:-}"
            shift 2 || { echo "tests/upgrade-beta1.2-to-1.3.sh: --firmware needs uefi|secureboot|bios" >&2; exit 2; } ;;
        --firmware=*)
            fw="${1#--firmware=}"; shift ;;
        uefi|secureboot|bios)
            fw="$1"; shift ;;
        -h|--help)
            echo "Usage: $0 [--iso PATH] [--apt-dir PATH] [--disk-gb N] [--reuse-disk] [--firmware uefi|secureboot|bios]"
            exit 0 ;;
        *)
            echo "tests/upgrade-beta1.2-to-1.3.sh: unknown argument '$1'" >&2
            exit 2 ;;
    esac
done
case "$fw" in
    uefi|secureboot|bios) ;;
    *) echo "tests/upgrade-beta1.2-to-1.3.sh: invalid firmware '$fw'" >&2; exit 2 ;;
esac
case "$disk_gb" in
    ''|*[!0-9]*) echo "tests/upgrade-beta1.2-to-1.3.sh: --disk-gb must be a positive integer" >&2; exit 2 ;;
esac
[ "$disk_gb" -ge 20 ] || { echo "tests/upgrade-beta1.2-to-1.3.sh: Beta 1.2 requires >= 20 GB disk (got $disk_gb)" >&2; exit 2; }

here="$(cd "$(dirname "$0")/.." && pwd)"
cd "$here" || exit 1
if [ -z "${NFUA_ISO_BUILD:-}" ] && [ ! -d "$here/build" ]; then
    NFUA_ISO_BUILD="$(getent passwd "$(id -u)" | cut -d: -f6)/.cache/nfua-iso-build"; export NFUA_ISO_BUILD
fi
B="${NFUA_ISO_BUILD:-$here/build}"
iso="${iso:-$B/beta1.2-baseline/nfua-os-beta1.2-amd64.iso}"
apt_dir="${apt_dir:-$B/out/apt}"
run="upgrade-beta12-13-$fw"
D="$B/vm/$run"
mkdir -p "$B/vm"

if [ "$reuse_disk" -eq 0 ] && [ ! -f "$iso" ]; then
    echo "tests/upgrade-beta1.2-to-1.3.sh: missing Beta 1.2 ISO: $iso" >&2
    exit 2
fi
if [ "$reuse_disk" -eq 1 ] && [ ! -f "$D/disk.qcow2" ]; then
    echo "tests/upgrade-beta1.2-to-1.3.sh: --reuse-disk requested but missing $D/disk.qcow2" >&2
    exit 2
fi
if [ ! -f "$apt_dir/dists/resolute/Release" ]; then
    echo "tests/upgrade-beta1.2-to-1.3.sh: missing APT repo Release in $apt_dir" >&2
    exit 2
fi

pass=0; fail=0
ok()   { echo "ok   $1"; pass=$((pass + 1)); }
bad()  { echo "FAIL $1"; fail=$((fail + 1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
pw="nfua-test"

http_pid=""
cleanup() {
    if [ -n "$http_pid" ]; then
        kill "$http_pid" 2>/dev/null || true
        wait "$http_pid" 2>/dev/null || true
        http_pid=""
    fi
}
trap cleanup EXIT

if [ "$reuse_disk" -eq 0 ]; then
    # Beta 1.2 Calamares flow (initialPartitioningChoice: none, click Erase disk at 655,331)
    ./nfua-iso qemu --firmware "$fw" --iso "$iso" --name "$run" --disk-gb "$disk_gb" --memory 6144 \
        --serial-edit --kernel-args " nfua.test=install" --seconds 480 \
        --key 95:alt+n --key 105:alt+n --key 115:alt+n --click 120:655,331 --key 128:alt+n \
        --key "135:'Test User'" --key 140:tab --key 140.5:tab --key 141:tab --key "143:'$pw'" \
        --key 146:tab --key "147:'$pw'" --key 152:alt+n --key 165:alt+i --key 172:alt+i \
        --shots 125,160,170,300,480 > "$D.install.out" 2>&1
    check "Beta 1.2 installer ran (VM up to the end)" "head -1 '$D.install.out' | grep -q \"'ok': True\""
    check "Beta 1.2 installer log has no errors" "! strings -a '$D/serial.log' | grep -qE 'Installation failed|Bad main script|ERROR: Job'"
    check "Beta 1.2 finish step ran" "strings -a '$D/serial.log' | grep -q 'install-step finish'"
    if [ "$fail" -gt 0 ]; then
        echo "$pass passed, $fail failed"
        exit 1
    fi
fi

# Start local HTTP server for --apt-dir on 127.0.0.1:<ephemeral port>
rm -f "$D/apt-http.port" "$D/apt-http.log"
python3 -I -c '
import functools, http.server, sys
directory, port_file = sys.argv[1], sys.argv[2]
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=directory)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
with open(port_file, "w") as f:
    f.write(str(srv.server_address[1]))
srv.serve_forever()
' "$apt_dir" "$D/apt-http.port" > "$D/apt-http.log" 2>&1 &
http_pid=$!

port=""
for _ in 1 2 3 4 5 6 7 8 9 10; do
    if [ -s "$D/apt-http.port" ]; then
        port="$(cat "$D/apt-http.port")"
        break
    fi
    sleep 0.5
done
if [ -z "$port" ] || ! python3 -I -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$port/dists/resolute/Release', timeout=5).read(64)" >/dev/null 2>&1; then
    echo "FAIL local HTTP server failed to serve $apt_dir"
    exit 1
fi

up_script=$(cat <<EOF
#!/bin/sh
exec >/var/log/nfua-up.log 2>&1
set -x
sed -i "s|^URIs:.*|URIs: http://10.0.2.2:$port|" /etc/apt/sources.list.d/nfuaos.sources
mkdir -p /tmp/s /tmp/p
ln -sf /etc/apt/sources.list.d/nfuaos.sources /tmp/s/
ln -sf /etc/apt/sources.list.d/ubuntu.sources /tmp/s/
ln -sf /etc/apt/preferences.d/nfuaos-pin /tmp/p/
printf 'Package: *\nPin: release o=Ubuntu\nPin-Priority: 50\n' >/tmp/p/zz-u
o="-o Dir::Etc::sourcelist=/dev/null -o Dir::Etc::sourceparts=/tmp/s -o Dir::Etc::preferencesparts=/tmp/p"
i=0; while [ \$i -lt 20 ]; do ip r|grep -q ^default && break; sleep 1; i=\$((i+1)); done
apt-get update \$o; u=\$?
DEBIAN_FRONTEND=noninteractive apt-get full-upgrade -y \$o; f=\$?
echo "UPGRADE_RC=\$u:\$f"
echo "== UPGRADE DONE =="
cat /var/log/nfua-up.log >/dev/ttyS0
sleep 2; systemctl reboot
EOF
)
up_b64="$(printf '%s\n' "$up_script" | base64 -w0)"
u_cmd1="echo '$up_b64'|base64 -d>/tmp/u.sh"
u_cmd2="echo '$pw'|sudo -S sh /tmp/u.sh"
ut1=90
ut1_ret="$(python3 -I -c "print(round($ut1 + 0.15 * ${#u_cmd1} + 2, 1))")"
ut2="$(python3 -I -c "print(round($ut1_ret + 2, 1))")"
ut2_ret="$(python3 -I -c "print(round($ut2 + 0.15 * ${#u_cmd2} + 2, 1))")"
u_secs="$(python3 -I -c "print(int(max(460, round($ut2_ret + 260))))")"

./nfua-iso qemu --firmware "$fw" --name "$run" --from-disk --net user --memory 6144 \
    --seconds "$u_secs" --shots "65,95,260,$u_secs" \
    --key 75:ctrl+alt+f3 --key 78:ret \
    --key "80:'testu'" --key 82:ret \
    --key "84:'$pw'" --key 86:ret \
    --key "$ut1:'$u_cmd1'" --key "$ut1_ret:ret" \
    --key "$ut2:'$u_cmd2'" --key "$ut2_ret:ret" > "$D.upgrade.out" 2>&1
cp -f "$D/disk-serial.log" "$D/upgrade-serial.log" 2>/dev/null || true
cleanup

U="$D/upgrade.txt"
strings -a "$D/upgrade-serial.log" | tr -d '\r' > "$U"
check "upgrade VM ran cleanly" "head -1 '$D.upgrade.out' | grep -q \"'ok': True\""
check "upgrade log reached serial console" "grep -q '== UPGRADE DONE ==' '$U'"
check "apt-get update and full-upgrade exited 0" "grep -qx 'UPGRADE_RC=0:0' '$U'"

post_script=$(cat <<'EOF'
#!/bin/sh
{ echo "== POST UPGRADE =="
echo "UPGRADE_RC=$(sed -n 's/^UPGRADE_RC=//p' /var/log/nfua-up.log|tail -1)"
dpkg-query -W -f='PKG ${Package} ${Version} ${Architecture} ${db:Status-Abbrev}\n' 'nfua-*' 'python3-nfua-*'
echo "AUDIT=$(dpkg --audit|wc -l) HOLD=$(apt-mark showhold|wc -l) BADPKG=$(dpkg-query -W -f='${db:Status-Abbrev}\n'|grep -cv '^ii ')"
echo "FAILED_UNITS=$(systemctl --failed --no-legend --plain|wc -l)"
systemctl --failed --no-legend --plain
echo "LIGHTDM=$(systemctl is-active lightdm) GREETER=$(pgrep -af nfua-greeter|wc -l) ROOT=$(stat -c '%u:%g:%a' /)"
cat /etc/apt/sources.list.d/nfuaos.sources
echo "== POST DONE =="; } >/tmp/p.txt 2>&1
cat /tmp/p.txt >/dev/ttyS0
EOF
)
post_b64="$(printf '%s\n' "$post_script" | base64 -w0)"
p_cmd1="echo '$post_b64'|base64 -d>/tmp/p.sh"
p_cmd2="echo '$pw'|sudo -S sh /tmp/p.sh"
pt1=90
pt1_ret="$(python3 -I -c "print(round($pt1 + 0.15 * ${#p_cmd1} + 2, 1))")"
pt2="$(python3 -I -c "print(round($pt1_ret + 2, 1))")"
pt2_ret="$(python3 -I -c "print(round($pt2 + 0.15 * ${#p_cmd2} + 2, 1))")"
p_secs="$(python3 -I -c "print(int(max(270, round($pt2_ret + 45))))")"

./nfua-iso qemu --firmware "$fw" --name "$run" --from-disk --memory 6144 \
    --seconds "$p_secs" --shots "60,65,$p_secs" \
    --key 75:ctrl+alt+f3 --key 78:ret \
    --key "80:'testu'" --key 82:ret \
    --key "84:'$pw'" --key 86:ret \
    --key "$pt1:'$p_cmd1'" --key "$pt1_ret:ret" \
    --key "$pt2:'$p_cmd2'" --key "$pt2_ret:ret" > "$D.post.out" 2>&1

P="$D/post-upgrade.txt"
strings -a "$D/disk-serial.log" | tr -d '\r' | sed -n '/== POST UPGRADE ==/,/== POST DONE ==/p' > "$P"
check "post-upgrade VM booted cleanly" "head -1 '$D.post.out' | grep -q \"'ok': True\""
check "post-upgrade boot shows login screen" "python3 -I '$here/tests/blank.py' '$D/disk-shot-065.png'"
if [ "$fw" != bios ]; then
    check "post-upgrade firmware boots 'NFUA OS'" "strings -a '$D/disk-serial.log' | grep -q 'starting Boot[0-9A-F]* \"NFUA OS\"'"
fi
check "post-upgrade inspection finished" "grep -q '== POST DONE ==' '$P'"
check "recorded upgrade exit code 0:0" "grep -qx 'UPGRADE_RC=0:0' '$P'"
check "nfua-os-desktop upgraded to 26.04~beta1.3" "grep -qE '^PKG nfua-os-desktop 26\.04~beta1\.3 all ii' '$P'"
check "nfua-release upgraded to 26.04~beta1.3" "grep -qE '^PKG nfua-release 26\.04~beta1\.3 all ii' '$P'"
check "nfua-keyring upgraded to 26.04~beta1.3" "grep -qE '^PKG nfua-keyring 26\.04~beta1\.3 all ii' '$P'"
check "python3-nfua-common upgraded to 0.2.54" "grep -qE '^PKG python3-nfua-common 0\.2\.54([^ ]*)? all ii' '$P'"
check "nfua-session upgraded to 0.1.4" "grep -qE '^PKG nfua-session 0\.1\.4([^ ]*)? all ii' '$P'"
check "0 held or broken dpkg packages" "grep -qx 'AUDIT=0 HOLD=0 BADPKG=0' '$P'"
check "0 failed systemd units" "grep -qx 'FAILED_UNITS=0' '$P'"
check "LightDM and nfua-greeter active, / is 0:0:755" "grep -qE '^LIGHTDM=active GREETER=[1-9][0-9]* ROOT=0:0:755\$' '$P'"
check "nfuaos.sources retains Enabled: yes" "grep -qx 'Enabled: yes' '$P'"

echo "$pass passed, $fail failed"
[ "$fail" -eq 0 ]
