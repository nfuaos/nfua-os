#!/usr/bin/python3 -I
# QEMU session checks of an installed disk (by hand, after tests/install.sh FIRMWARE):
#   python3 tests/session-checks.py [RUN (install-uefi)] [FIRMWARE (uefi)]
# Builds the timed key list and runs ./nfua-iso qemu --from-disk --memory 6144; then an inspect boot
# (./nfua-iso qemu --name RUN --reuse-disk --serial-edit --kernel-args " nfua.test=inspect") prints the check
# files under "== session checks". Two sign-ins; a terminal writes check files into the test user's home with
# scale.json 1.5 between them; pkexec shows the polkit dialog; Start menu; lock screen; screenshots.
import os, subprocess, sys
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
pw = "nfua-test"
def L2(n):
    return ("(echo == env; env | grep -E 'SCALE|XCURSOR|XDG_CURRENT|DESKTOP_SESSION|GDK_'; echo == xfconf; "
            "xfconf-query -c xsettings -p /Xft/DPI; xfconf-query -c xfwm4 -p /general/theme; "
            "xfconf-query -c xsettings -p /Gtk/CursorThemeSize; echo == procs; pgrep -a polkit; pgrep -af nfua-power; id; "
            "ls -l /usr/bin/nfua-scale-signin; /usr/sbin/getcap /usr/libexec/nfua/nfua-taskmgr-gpu-pmu; ls -A /usr/local; "
            "free -m; ls ~/.config/autostart ~/Desktop; cat ~/.local/state/nfua/session/low-ram.json; "
            "echo restore entries: $(grep -c 'restore points' /boot/grub/grub.cfg); systemctl is-enabled smbd wsdd-server) "
            "> ~/nfua-check-%d.txt 2>&1" % n)
L1 = "mkdir -p ~/.config/nfua/shell && echo '{\"scale\": 1.5}' > ~/.config/nfua/shell/scale.json"
keys, shots = [], []
t = [0.0]
def at(s): t[0] = s
def key(k, gap=2.0): keys.append("%g:%s" % (t[0], k)); t[0] += gap
def text(s, gap=2.0): keys.append("%g:'%s'" % (t[0], s)); t[0] += 0.15 * len(s) + gap
def shot(dt=0): shots.append(int(t[0] + dt))
shots.append(60)
at(75); key("ret", 4); text(pw, 1); key("ret", 45)                       # first sign-in (Welcome)
shot(-5); key("meta_l+r", 3); text("xfce4-terminal", 1); key("ret", 8)
text(L1, 1); key("ret", 2); text(L2(1), 1); key("ret", 4); shot(-1)
text("xfce4-session-logout --logout", 1); key("ret", 30); shot(-2)      # back at the sign-in screen
key("ret", 4); text(pw, 1); key("ret", 50); shot(-3)                     # second sign-in (scale 1.5)
key("meta_l+r", 3); text("xfce4-terminal", 1); key("ret", 8)
text(L2(2), 1); key("ret", 4)
text("pkexec true", 1); key("ret", 7); shot(-1)                         # the polkit password dialog
key("esc", 4); text("exit", 1); key("ret", 6); shot(-1)                  # desktop + tray
key("meta_l", 4); shot(-1); key("esc", 4)                                # Start menu
key("meta_l+r", 3); text("nfua-lockscreen --lock", 1); key("ret", 8); shot(-1)
end = int(t[0] + 6)
run = sys.argv[1] if len(sys.argv) > 1 else "install-uefi"
fw = sys.argv[2] if len(sys.argv) > 2 else "uefi"
cmd = ["./nfua-iso", "qemu", "--firmware", fw, "--name", run, "--from-disk", "--memory", "6144", "--seconds", str(end),
       "--shots", ",".join(str(s) for s in sorted(set([65] + shots + [end - 2])))]
for k in keys:
    cmd += ["--key", k]
print(" ".join(cmd[:10]), "...", len(keys), "keys, end", end, "shots", sorted(set(shots)), flush=True)
sys.exit(subprocess.call(cmd))
