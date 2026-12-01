"""A throwaway home for the resolver and command-line tests: folders, files, stand-in programs
(they are never run: every test resolves only, or launches through NFUA_RUN_DRYRUN), a names
table whose programs are those stand-ins, an fstab and an ssh config.

    sb = Sandbox()            # under $W when the harness runs us, else ~/.cache/nfua-run-test
    sb.ctx()                  # resolver.Context over it
    sb.env                    # the environment for subprocesses (HOME, PATH, XDG_*, NFUA_RUN_*)
"""

import os
import pwd
import shutil
import sys
import tempfile
import tomllib

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
sys.path.insert(0, HERE)
import wire  # noqa: E402  (finds the library)
import resolver  # noqa: E402

# Stand-ins: if one is ever started it leaves a line in <sandbox>/RAN (the tests check there is none).
CONSOLE = '#!/bin/sh\necho "$0 $*" >> "${0%/*}/../RAN"\n'
GUI_PY = ("#!/usr/bin/python3\nimport os, sys\nopen(os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), '..', 'RAN'), 'a')"
          ".write(' '.join(sys.argv) + '\\n')\nif False:\n    from PyQt6.QtWidgets import QApplication\n")


def toml_value(v):
    if isinstance(v, str):
        return '"%s"' % v.replace("\\", "\\\\").replace('"', '\\"')
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(toml_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join("%s = %s" % (toml_value(k), toml_value(x)) for k, x in v.items()) + " }"
    raise TypeError(v)


def dump_toml(data):
    out = []
    for sec, body in data.items():
        out.append("[%s]" % sec)
        for k, v in body.items():
            out.append("%s = %s" % (toml_value(k), toml_value(v)))
        out.append("")
    return "\n".join(out)


class Sandbox:
    def __init__(self, missing=()):
        base = os.environ.get("W") or os.path.join(REAL_HOME, ".cache", "nfua-run-test")
        os.makedirs(base, exist_ok=True)
        self.root = tempfile.mkdtemp(prefix="sb-", dir=base)
        r = self.root
        self.home = os.path.join(r, "home")
        self.bin = os.path.join(r, "bin")
        self.apps = os.path.join(r, "appbin")
        self.data = os.path.join(self.home, ".local", "share")
        self.cfg = os.path.join(self.home, ".config")
        self.mnt = os.path.join(r, "mnt", "desktop")
        for d in (self.home, self.bin, self.apps, self.data, self.cfg, self.mnt,
                  os.path.join(self.data, "applications"), os.path.join(self.home, ".ssh")):
            os.makedirs(d, exist_ok=True)
        # folders and files
        for d in ("Desktop", "Downloads", "Documents", "Pictures", "Music", "Videos", "Templates",
                  "Public", "My Folder", "Desktop/Screenshots", ".hidden"):
            os.makedirs(os.path.join(self.home, d), exist_ok=True)
        self.write("Documents/todo.txt", "buy milk\n")
        self.write("Pictures/cat.png", "\x89PNG\r\n\x1a\n")
        self.write("My Folder/report.txt", "x\n")
        self.write("notes.txt", "hello\n")
        self.write("myscript.sh", CONSOLE, 0o755)
        self.write("guiscript.py", GUI_PY, 0o755)
        self.write("ntfs-file.txt", "not a program although executable\n", 0o755)
        with open(os.path.join(self.cfg, "user-dirs.dirs"), "w") as f:
            for k, v in (("DESKTOP", "Desktop"), ("DOWNLOAD", "Downloads"), ("DOCUMENTS", "Documents"),
                         ("PICTURES", "Pictures"), ("MUSIC", "Music"), ("VIDEOS", "Videos"),
                         ("TEMPLATES", "Templates"), ("PUBLICSHARE", "Public")):
                f.write('XDG_%s_DIR="$HOME/%s"\n' % (k, v))
        with open(os.path.join(self.cfg, "mimeapps.list"), "w") as f:
            f.write("[Default Applications]\ntext/plain=nfua-notepad.desktop\n"
                    "image/png=nfua-photoviewer.desktop\nx-scheme-handler/steam=steam.desktop\n")
        # commands on PATH (stand-ins, never run)
        self.write_bin("consoletool", CONSOLE)
        self.write_bin("guitool", GUI_PY)
        self.write_bin("htopbin", CONSOLE)
        self.write_bin("viewerbin", GUI_PY)
        self.write_bin("xdg-open", CONSOLE)
        self.write_bin("xfce4-terminal", CONSOLE)
        self.write_bin("sh", CONSOLE)
        for p in ("poweroff", "reboot", "systemctl", "loginctl", "shutdown", "sudo"):
            self.write_bin(p, CONSOLE)
        shutil.copy("/usr/bin/true", os.path.join(self.bin, "elfconsole"))
        self.gui_elf = None
        for cand in ("/usr/bin/xclock", "/usr/bin/xeyes", "/usr/bin/xmessage", "/usr/bin/xev"):
            if os.path.exists(cand):
                shutil.copy(cand, os.path.join(self.bin, "elfgui"))
                self.gui_elf = cand
                break
        # .desktop entries
        self.desktop("google-chrome", Name="Google Chrome", Exec="guitool --new %U")
        self.desktop("steam", Name="Steam", Exec="guitool -steam %U", MimeType="x-scheme-handler/steam;")
        self.desktop("htop", Name="Htop", Exec="htopbin", Terminal="true")
        self.desktop("hidden-app", Name="Hidden App", Exec="guitool", Hidden="true")
        self.desktop("kde-only", Name="Kde Only", Exec="guitool", OnlyShowIn="KDE;")
        self.desktop("org.example.Viewer", Name="Image Viewer", Exec="viewerbin %f")
        self.desktop("mytask", Name="My Task Manager", Exec="guitool --tasks")
        self.desktop("missing-prog", Name="Missing Prog", Exec="does-not-exist-anywhere")
        self.desktop("powerapp", Name="Power App", Exec="systemctl poweroff")
        # the names table: every program a stand-in
        with open(os.path.join(HERE, "names.toml"), "rb") as f:
            table = tomllib.load(f)
        apps = {}
        for key in table["apps"]:
            if key in ("terminal", "terminal_run", "terminal_app", "opener"):
                continue
            path = os.path.join(self.apps, key)
            if key not in missing:
                self.write_file(path, GUI_PY, 0o755)
            apps[key] = [[path]]
        apps["terminal"] = [["xfce4-terminal"]]
        apps["terminal_run"] = [["xfce4-terminal", "--hold", "-x"]]
        apps["terminal_app"] = [["xfce4-terminal", "-x"]]
        apps["opener"] = [["xdg-open"]]
        apps["explorer"] = [["/usr/bin/python3", os.path.join(self.apps, "explorer.py")]]
        if "explorer" not in missing:
            self.write_file(os.path.join(self.apps, "explorer.py"), GUI_PY, 0o644)
        table["apps"] = apps
        self.names = os.path.join(r, "names.toml")
        with open(self.names, "w") as f:
            f.write(dump_toml(table))
        # fstab + ssh
        for share in ("Media Share", "Downloads", "Photos"):
            os.makedirs(os.path.join(self.mnt, share), exist_ok=True)
        os.makedirs(os.path.join(self.mnt, "Downloads", "Movies"), exist_ok=True)
        self.fstab = os.path.join(r, "fstab")
        with open(self.fstab, "w") as f:
            f.write("UUID=1 / ext4 defaults 0 1\n")
            for share in ("Media\\040Share", "Downloads", "Photos"):
                f.write("//10.0.0.5/%s %s/%s cifs username=guest 0 0\n" % (share, self.mnt, share))
        self.mounts = os.path.join(r, "mounts")
        with open(self.mounts, "w") as f:
            f.write("UUID=1 / ext4 defaults 0 1\n")
        with open(os.path.join(self.home, ".ssh", "config"), "w") as f:
            f.write("Host fileserver nas-box 10.0.0.5\n    HostName 10.0.0.5\n    User x\n"
                    "Host other\n    HostName 10.0.0.9\n")
        # the user's own names table laid over the shipped one: one more server name
        os.makedirs(os.path.join(self.cfg, "nfua", "run"), exist_ok=True)
        with open(os.path.join(self.cfg, "nfua", "run", "names.toml"), "w") as f:
            f.write('[smb]\naliases = { storage = "10.0.0.5" }\n')
        self.env = {
            "HOME": self.home, "PATH": self.bin, "USER": "tester", "LOGNAME": "tester",
            "XDG_CONFIG_HOME": self.cfg, "XDG_DATA_HOME": self.data, "XDG_DATA_DIRS": os.path.join(r, "nodata"),
            "XDG_CACHE_HOME": os.path.join(self.home, ".cache"), "TMPDIR": os.path.join(r, "tmp"),
            "XDG_RUNTIME_DIR": os.path.join(r, "run"),
            "NFUA_RUN_NAMES": self.names, "NFUA_RUN_FSTAB": self.fstab,
            "NFUA_RUN_MOUNTS": self.mounts,
            "NFUA_RUN_DRYRUN": os.path.join(r, "launches.jsonl"),
            "NFUA_RUN_SERVER": os.path.join(r, "run", "nfua-run.sock"),
            "LANG": "C.UTF-8",
        }
        if wire.LIB:
            self.env["NFUA_COMMON"] = wire.LIB
        os.makedirs(self.env["TMPDIR"], exist_ok=True)
        os.makedirs(self.env["XDG_RUNTIME_DIR"], mode=0o700, exist_ok=True)

    def write(self, rel, text, mode=0o644):
        self.write_file(os.path.join(self.home, rel), text, mode)

    def write_bin(self, name, text):
        self.write_file(os.path.join(self.bin, name), text, 0o755)

    @staticmethod
    def write_file(path, text, mode):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, mode)

    def desktop(self, did, **keys):
        keys = dict({"Type": "Application"}, **keys)
        with open(os.path.join(self.data, "applications", did + ".desktop"), "w") as f:
            f.write("[Desktop Entry]\n" + "".join("%s=%s\n" % kv for kv in keys.items()))

    def ran(self):
        """Lines left by stand-ins that were really started (must stay empty)."""
        try:
            with open(os.path.join(self.root, "RAN")) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def launches(self):
        import json
        try:
            with open(self.env["NFUA_RUN_DRYRUN"]) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def ctx(self):
        return resolver.Context(env=self.env, names=self.names, fstab=self.fstab, timeout=2)

    def app(self, key):
        return os.path.join(self.apps, key)

    def cleanup(self):
        if os.path.realpath(self.root).startswith(os.path.realpath(os.path.dirname(self.root)) + os.sep):
            shutil.rmtree(self.root, ignore_errors=True)
