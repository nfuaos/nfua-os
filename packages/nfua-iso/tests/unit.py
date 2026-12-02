"""Fast checks of the pipeline: config, path safety, boot menu, gate self-check.
Runs with NFUA_ISO_BUILD pointing at a throwaway folder (tests/all.sh makes it)."""
import os
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from nfua_iso import config, debs, flatpakrepo, gate, iso, paths, mmdeb, runner, sources  # noqa: E402


class Config(unittest.TestCase):
    def test_variants_load(self):
        for name in ("standard", "nvidia"):
            v = config.variant(name)
            self.assertEqual(v["version"], "beta1.3")
            self.assertTrue(config.packages(v))
            self.assertTrue(config.iso_name(v).endswith("-beta1.3-amd64.iso"))

    def test_m200_thermald_included_for_intel(self):
        self.assertNotIn("thermald", config.package_list("never"))
        self.assertIn("thermald", config.package_list("base"))
        for name in ("standard", "nvidia"):
            self.assertIn("thermald", config.packages(config.variant(name)))

    def test_firmware_is_listed(self):
        v = config.variant("standard")
        self.assertIn("linux-firmware", config.packages(v))

    def test_never_list_is_enforced(self):
        v = dict(config.variant("standard"))
        v["lists"] = list(v["lists"]) + ["never"]
        with self.assertRaises(config.ConfigError):
            config.packages(v)

    def test_mirror_is_the_signed_snapshot(self):
        v = config.variant("standard")
        for line in config.mirror_lines(v):
            self.assertIn("signed-by=" + paths.ARCHIVE_KEYRING, line)
            self.assertIn("https://snapshot.ubuntu.com/ubuntu/" + v["snapshot"], line)

    def test_nvidia_adds_only_nvidia(self):
        s, n = config.variant("standard"), config.variant("nvidia")
        extra = set(config.packages(n)) - set(config.packages(s))
        self.assertTrue(extra)
        self.assertTrue(all("nvidia" in p for p in extra))

    def test_nvidia_driver_only_in_the_nvidia_variant(self):
        # README 7: the standard image lists no NVIDIA driver part (gate B checks the built image)
        s, n = config.variant("standard"), config.variant("nvidia")
        self.assertFalse(gate.nvidia_variant(s))
        self.assertTrue(gate.nvidia_variant(n))
        self.assertEqual([p for p in config.packages(s) if gate.NVIDIA_PACKAGE.match(p)], [])
        self.assertTrue(all(gate.NVIDIA_PACKAGE.match(p) for p in config.package_list("nvidia")))
        for name in os.listdir(os.path.join(paths.CONFIG, "variants")):
            v = config.variant(name[:-5])
            self.assertEqual("nvidia" in v["lists"], "nvidia" in v["name"], name)


# The polkit authentication agent's own autostart entry (package mate-polkit-common 1.26.1-6,
# /etc/xdg/autostart/polkit-mate-authentication-agent-1.desktop, as installed on the build PC)
POLKIT_AGENT = "mate-polkit"
POLKIT_AUTOSTART = "polkit-mate-authentication-agent-1.desktop"
POLKIT_ENTRY = """[Desktop Entry]
Name=PolicyKit Authentication Agent
Exec=/usr/libexec/polkit-mate-authentication-agent-1
Terminal=false
Type=Application
NoDisplay=true
NotShowIn=GNOME;KDE;
"""
# the session LightDM starts (live and installed, M3): nfua-session's nfua.desktop (DesktopNames=NFUA;XFCE);
# xfce4-session 4.20 matches OnlyShowIn / NotShowIn against a fixed XFCE (plan 1.4 blocker 1)
SESSION_DESKTOP = "XFCE"


def _autostarts(entry, desktop):
    """True when an XDG autostart ENTRY (text) starts in a session whose XDG_CURRENT_DESKTOP is
    DESKTOP (the autostart spec: Hidden, OnlyShowIn, NotShowIn)."""
    keys, group = {}, None
    for line in entry.splitlines():
        line = line.strip()
        if line.startswith("["):
            group = line
        elif group == "[Desktop Entry]" and "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            keys[k.strip()] = v.strip()
    if keys.get("Hidden", "").lower() == "true" or keys.get("Type", "Application") != "Application":
        return False
    only = [d for d in keys.get("OnlyShowIn", "").split(";") if d]
    if only and desktop not in only:
        return False
    if desktop in [d for d in keys.get("NotShowIn", "").split(";") if d]:
        return False
    return bool(keys.get("Exec"))


class Packages(unittest.TestCase):
    """What a fresh install needs although the image installs without Recommends (wave B0 I1 / I2)."""

    def test_boot_network_and_disk_basics(self):
        base = config.package_list("base")
        for p in ("cryptsetup-initramfs", "initramfs-tools", "wpasupplicant", "dnsmasq-base", "memtest86+",
                  "cups-browsed", "sane-airscan", "steam-devices", "network-manager-openvpn", "openvpn",
                  "wireguard-tools"):
            self.assertIn(p, base)
        apps = config.package_list("apps")
        for p in ("7zip-rar", "unrar", "poppler-utils"):
            self.assertIn(p, apps)

    def test_desktop_basics(self):
        desk = config.package_list("desktop")
        for p in ("xserver-xorg-video-fbdev", "xserver-xorg-video-vesa", "libspa-0.2-bluetooth", "pipewire-alsa",
                  POLKIT_AGENT, "xdg-user-dirs", "avahi-daemon", "libnss-mdns", "python3-gi", "gir1.2-gtk-3.0",
                  "gir1.2-vte-2.91", "libvte-2.91-0", "micro", "tesseract-ocr"):
            self.assertIn(p, desk)
        live = set(config.package_list("live-only"))
        never = set(config.package_list("never"))
        for name in ("standard", "nvidia"):
            pk = config.packages(config.variant(name))
            self.assertIn(POLKIT_AGENT, pk)
            for p in ("memtest86+", "gir1.2-vte-2.91", "libvte-2.91-0", "micro", "tesseract-ocr"):
                self.assertIn(p, pk, (name, p))
            self.assertNotIn(POLKIT_AGENT, live)                            # the installed system keeps it
        for p in ("memtest86+", "gir1.2-vte-2.91", "libvte-2.91-0", "micro", "tesseract-ocr"):
            self.assertNotIn(p, live, p)
            self.assertNotIn(p, never, p)

    def test_wave_c0_runtime_packages_and_m85_file(self):
        base = config.package_list("base")
        fw = config.package_list("firmware")
        desk = config.package_list("desktop")
        apps = config.package_list("apps")
        live = set(config.package_list("live-only"))
        never = set(config.package_list("never"))
        self.assertIn("firmware-sof-signed", fw)
        for p in ("alsa-ucm-conf", "alsa-utils", "rfkill", "iw", "file", "network-manager-openvpn",
                  "openvpn", "wireguard-tools", "power-profiles-daemon", "smbclient",
                  "libsecret-tools", "python3-systemd", "hwdata"):
            self.assertIn(p, base)
        for p in ("x11-utils", "xinput", "qt6-image-formats-plugins", "kimageformat6-plugins"):
            self.assertIn(p, desk)
        for p in ("poppler-utils", "ffmpeg"):
            self.assertIn(p, apps)
        want = {"firmware-sof-signed", "alsa-ucm-conf", "alsa-utils", "rfkill", "iw", "file",
                "network-manager-openvpn", "openvpn", "wireguard-tools", "poppler-utils", "xinput",
                "power-profiles-daemon", "smbclient", "qt6-image-formats-plugins",
                "kimageformat6-plugins", "libsecret-tools", "python3-systemd", "hwdata", "ffmpeg"}
        for name in ("standard", "nvidia"):
            pk = set(config.packages(config.variant(name)))
            self.assertTrue(want <= pk, (name, want - pk))
        self.assertEqual(want & live, set())
        self.assertEqual(want & never, set())

    def test_polkit_agent_starts_in_the_session(self):
        with open(os.path.join(paths.CONFIG, "files", "common", "etc", "lightdm", "lightdm.conf.d",
                               "50-nfua.conf")) as f:
            conf = f.read().split()
        self.assertIn("user-session=nfua", conf)
        self.assertIn("greeter-session=nfua-greeter", conf)
        self.assertTrue(_autostarts(POLKIT_ENTRY, SESSION_DESKTOP))
        # the rule itself: hidden, other desktops only, or this desktop excluded do not start
        for bad in ("Hidden=true", "OnlyShowIn=MATE;", "NotShowIn=GNOME;XFCE;"):
            self.assertFalse(_autostarts(POLKIT_ENTRY.replace("NotShowIn=GNOME;KDE;", bad), SESSION_DESKTOP), bad)
        # nothing of ours hides or replaces the package's entry (an autostart file of the same name)
        for d, _x, fs in os.walk(os.path.join(paths.CONFIG, "files")):
            self.assertNotIn(POLKIT_AUTOSTART, fs, d)
        # on a build machine that has the package, its real entry says the same
        real = os.path.join("/etc/xdg/autostart", POLKIT_AUTOSTART)
        if os.path.isfile(real):
            with open(real, encoding="utf-8") as f:
                text = f.read()
            self.assertTrue(_autostarts(text, SESSION_DESKTOP))
            self.assertIn("Exec=/usr/libexec/polkit-mate-authentication-agent-1", text.splitlines())
        # nfua-polkit-agent ships as the primary NFUA session agent (keeping mate-polkit as fallback)
        meta = config.package_list("nfua-os-desktop", folder="meta")
        self.assertIn("nfua-polkit-agent", meta)
        rs = {r["name"]: r for r in sources.repos()}
        self.assertIn("nfua-polkit-agent", rs)
        inst = _repo_file("nfua-polkit-agent", "install.py")
        if inst is not None:
            self.assertIn("/etc/xdg/xdg-nfua/autostart/", inst)
            self.assertIn(POLKIT_AUTOSTART[:-len(".desktop")], inst)
            self.assertIn("Hidden=true", inst)
            self.assertIn("st.autostart(", inst)


class VideoDecode(unittest.TestCase):
    """Hardware video decode by default (M-16): the VA-API drivers in the lists, the component they
    come from, the NVIDIA one only with the NVIDIA driver, the browser's non-locking defaults."""
    POLICY = os.path.join(paths.CONFIG, "files", "common", *gate.BROWSER_POLICY.split("/"))

    def test_va_drivers_in_every_image(self):
        desk = config.package_list("desktop")
        for p in ("mesa-libgallium", "intel-media-va-driver-non-free", "i965-va-driver", "libva-drm2"):
            self.assertIn(p, desk)
        for name in ("standard", "nvidia"):
            pk = config.packages(config.variant(name))
            self.assertIn("intel-media-va-driver-non-free", pk)
            self.assertNotIn("intel-media-va-driver", pk)       # the free build conflicts with it
            self.assertNotIn("mesa-va-drivers", pk)             # only a provided name in this release

    def test_multiverse_is_a_component_of_every_image(self):
        for name in os.listdir(os.path.join(paths.CONFIG, "variants")):
            v = config.variant(name[:-5])
            self.assertEqual(v["components"], ["main", "restricted", "universe", "multiverse"], name)
            for line in config.mirror_lines(v):
                self.assertTrue(line.endswith(" main restricted universe multiverse"), line)
        with open(os.path.join(paths.CONFIG, "hooks", "80-sources.sh")) as f:
            self.assertEqual(f.read().count("Components: main restricted universe multiverse"), 2)

    def test_nvidia_va_driver_only_with_the_nvidia_driver(self):
        self.assertIn("nvidia-vaapi-driver", config.package_list("nvidia"))
        self.assertNotIn("nvidia-vaapi-driver", config.packages(config.variant("standard")))
        self.assertIn("nvidia-vaapi-driver", config.packages(config.variant("nvidia")))
        # the installer's gpudriver step removes it with the driver: the same name rule (hook 77, gate B)
        self.assertTrue(gate.NVIDIA_PACKAGE.match("nvidia-vaapi-driver"))
        for f in os.listdir(os.path.join(paths.CONFIG, "packages")):
            if f != "nvidia.list" and f.endswith(".list"):
                self.assertNotIn("nvidia-vaapi-driver", config.package_list(f[:-5]), f)

    def test_policy_is_valid_and_non_locking(self):
        import json
        with open(self.POLICY, "rb") as f:
            data = f.read()
        doc = json.loads(data)
        self.assertEqual(gate.browser_policy_problems(data), [])
        pol = doc["policies"]
        self.assertEqual(set(pol), {"Preferences", "FirefoxHome", "FirefoxSuggest"})
        self.assertNotIn(b'"status": "locked"', data.lower())
        self.assertNotIn(b'"locked": true', data.lower())
        for name, val in pol["Preferences"].items():
            self.assertEqual(val["Status"], "default", name)
        for name in ("media.ffmpeg.vaapi.enabled", "media.hardware-video-decoding.force-enabled",
                     "gfx.webrender.all", "widget.dmabuf.force-enabled"):
            self.assertEqual(pol["Preferences"][name], {"Value": True, "Status": "default"}, name)
        # telemetry and sponsored content off by default; home page and search engine not forced
        self.assertIs(pol["Preferences"]["datareporting.policy.dataSubmissionEnabled"]["Value"], False)
        self.assertEqual(pol["FirefoxHome"], {"SponsoredTopSites": False, "SponsoredPocket": False,
                                              "SponsoredStories": False, "Locked": False})
        self.assertIs(pol["FirefoxSuggest"]["SponsoredSuggestions"], False)
        self.assertIs(pol["FirefoxSuggest"]["Locked"], False)
        for forced in ("Homepage", "SearchEngines", "DefaultSearchEngine", "DisableTelemetry",
                       "DisableFirefoxStudies"):
            self.assertNotIn(forced, pol)

    def test_policy_rule_catches_locking_files(self):
        with open(self.POLICY, "rb") as f:
            good = f.read()
        bad = {"not JSON": good[:-3],
               "a locked preference": good.replace(b'"Status": "default"', b'"Status": "locked"', 1),
               "a user preference": good.replace(b'"Status": "default"', b'"Status": "user"', 1),
               "Locked true": good.replace(b'"Locked": false', b'"Locked": true', 1),
               "a forced home page": good.replace(b'"FirefoxHome"', b'"Homepage": {"URL": "x", "Locked": false}, "FirefoxHome"'),
               "an enforcing policy": good.replace(b'"FirefoxHome"', b'"DisableTelemetry": true, "FirefoxHome"'),
               "a decode pref off": good.replace(b'"gfx.webrender.all": {"Value": true', b'"gfx.webrender.all": {"Value": false'),
               "no Preferences": b'{"policies": {}}'}
        for what, data in bad.items():
            self.assertTrue(gate.browser_policy_problems(data), what)

    def test_policy_goes_into_the_image(self):
        # hook 10-files copies files/common into the image (installed system too: not live-only)
        with open(os.path.join(paths.CONFIG, "hooks", "10-files.sh")) as f:
            self.assertIn('cp -r --no-preserve=ownership "$NFUA_ISO_CONFIG/files/common/." "$root/"', f.read())
        self.assertFalse(os.path.exists(os.path.join(paths.CONFIG, "files", "live", *gate.BROWSER_POLICY.split("/"))))

    def test_own_texts_name_no_brand(self):
        # our comments say "the browser"; only the package's own path names it
        for f in (os.path.join(paths.CONFIG, "packages", "desktop.list"),
                  os.path.join(paths.CONFIG, "packages", "nvidia.list")):
            with open(f) as fh:
                self.assertNotIn("firefox", fh.read().lower().replace("files/common/etc/firefox/policies", ""), f)


class Paths(unittest.TestCase):
    def test_inside_refuses_outside(self):
        with self.assertRaises(paths.PathError):
            paths.inside("/etc/passwd")
        with self.assertRaises(paths.PathError):
            paths.inside(os.path.join(paths.build_dir(), "..", "x"))
        paths.inside(os.path.join(paths.build_dir(), "a", "b"))

    def test_build_dir_never_home_or_root(self):
        old = os.environ.get("NFUA_ISO_BUILD")
        try:
            for bad in ("/", os.path.expanduser("~")):
                os.environ["NFUA_ISO_BUILD"] = bad
                with self.assertRaises(paths.PathError):
                    paths.build_dir()
        finally:
            if old is None:
                os.environ.pop("NFUA_ISO_BUILD", None)
            else:
                os.environ["NFUA_ISO_BUILD"] = old

    def test_mmdebstrap_runs_in_a_user_namespace(self):
        import tempfile
        old = os.environ.get("NFUA_ISO_BUILD")
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["NFUA_ISO_BUILD"] = tmp
            try:
                os.makedirs(paths.sub("tools", "mmdebstrap", "usr", "bin"), exist_ok=True)
                open(paths.sub(*mmdeb.MMDEBSTRAP), "w").close()
                v = config.variant("standard")
                cmd = mmdeb.command(v, ["a"], paths.sub("x.tar"), paths.sub("cache"))
                self.assertIn("unshare", cmd)
                self.assertIn("--map-root-user", cmd)
                self.assertIn("--mode=root", cmd)
                self.assertIn("--format=tar", cmd)
                self.assertIn('--aptopt=Acquire::Retries "10"', cmd)
                self.assertIn('--aptopt=Acquire::https::Pipeline-Depth "0"', cmd)
                self.assertNotIn("sudo", cmd)
                self.assertFalse(any(a.startswith("--essential-hook=") for a in cmd))

                cmd_ess = mmdeb.command(v, ["a"], paths.sub("x.tar"), paths.sub("cache"),
                                        setup_hooks=["echo setup"], essential_hooks=["echo ess"],
                                        hooks=["echo cust"])
                i_setup = cmd_ess.index("--setup-hook=echo setup")
                i_ess = cmd_ess.index("--essential-hook=echo ess")
                i_cust = cmd_ess.index("--customize-hook=echo cust")
                self.assertLess(i_setup, i_ess)
                self.assertLess(i_ess, i_cust)
            finally:
                if old is None:
                    os.environ.pop("NFUA_ISO_BUILD", None)
                else:
                    os.environ["NFUA_ISO_BUILD"] = old

    def test_image_diverts_update_initramfs_only_for_image_build(self):
        from nfua_iso import image, tools, builder
        self.assertIn("dpkg-divert --local --rename --add /usr/sbin/update-initramfs",
                      image.INITRAMFS_DIVERT_HOOK)
        self.assertIn("exit 0", image.INITRAMFS_DIVERT_HOOK)
        with open(os.path.join(REPO, "nfua_iso", "image.py")) as f:
            img_src = f.read()
        self.assertIn("essential_hooks=[INITRAMFS_DIVERT_HOOK]", img_src)
        for mod in (tools, builder):
            with open(mod.__file__) as f:
                self.assertNotIn("essential_hooks", f.read())


class Boot(unittest.TestCase):
    def test_grub_menu(self):
        cfg = iso.grub_cfg(config.variant("standard"))
        for field in ("@TITLE@", "@VERSION@", "@EXTRA@"):
            self.assertNotIn(field, cfg)
        self.assertIn("boot=casper", cfg)
        self.assertIn('menuentry "Try or install NFUA OS"', cfg)
        self.assertIn("nomodeset", cfg)
        self.assertNotIn("nfua.freegpu", cfg)
        self.assertNotIn("open-source graphics driver", cfg)

    def test_nvidia_grub_menu_includes_freegpu_entry(self):
        cfg = iso.grub_cfg(config.variant("nvidia"))
        for field in ("@TITLE@", "@VERSION@", "@EXTRA@"):
            self.assertNotIn(field, cfg)
        self.assertIn('menuentry "Try or install NFUA OS (open-source graphics driver)" --id freegpu {', cfg)
        self.assertIn("modprobe.blacklist=nvidia,nvidia_drm,nvidia_modeset,nvidia_uvm", cfg)
        self.assertIn("nouveau.modeset=1", cfg)
        self.assertIn("nfua.freegpu", cfg)


class Hooks(unittest.TestCase):
    def test_every_hook_sources_the_guard(self):
        hooks = sorted(f for f in os.listdir(os.path.join(paths.CONFIG, "hooks")) if f.endswith(".sh"))
        self.assertTrue(hooks)
        for h in hooks:
            p = os.path.join(paths.CONFIG, "hooks", h)
            self.assertTrue(os.access(p, os.X_OK), h)
            with open(p) as f:
                self.assertIn('. "$NFUA_ISO_CONFIG/hooks/guard.inc"', f.read(), h)

    def test_hook_80_sources_enables_i386_after_build_apt_steps(self):
        import json
        import shutil
        import subprocess
        import tempfile
        hooks = sorted(f for f in os.listdir(os.path.join(paths.CONFIG, "hooks")) if f.endswith(".sh"))
        i80 = hooks.index("80-sources.sh")
        for earlier in ("20-firefox.sh", "76-pool.sh", "77-nvidia-lists.sh"):
            self.assertGreater(i80, hooks.index(earlier), earlier)
        os.makedirs(paths.sub("tmp"), exist_ok=True)
        root = tempfile.mkdtemp(prefix="mmdebstrap.nfuatest-", dir=paths.sub("tmp"))
        tools = tempfile.mkdtemp(prefix="nfua-iso-hook80-", dir=paths.build_dir())
        try:
            os.makedirs(os.path.join(root, "etc/apt/sources.list.d"))
            with open(os.path.join(root, "etc/apt/sources.list"), "w") as f:
                f.write("deb https://snapshot.example.invalid/ubuntu resolute main\n")
            bindir = os.path.join(tools, "bin")
            os.makedirs(bindir)
            standin = os.path.join(tools, "standin")
            with open(os.path.join(bindir, "chroot"), "w") as f:
                f.write(RECORD_CHROOT)
            os.chmod(os.path.join(bindir, "chroot"), 0o755)
            env = {"PATH": bindir + ":/usr/bin:/bin", "LANG": "C", "NFUA_STANDIN": standin,
                   "NFUA_ISO_CONFIG": paths.CONFIG, "NFUA_ISO_BUILD": paths.build_dir(),
                   "NFUA_ISO_SUITE": "resolute"}
            r = subprocess.run(["sh", os.path.join(paths.CONFIG, "hooks", "80-sources.sh"), root],
                               env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertFalse(os.path.exists(os.path.join(root, "etc/apt/sources.list")))
            self.assertTrue(os.path.isfile(os.path.join(root, "etc/apt/sources.list.d/ubuntu.sources")))
            with open(standin + ".chroot") as f:
                calls = [json.loads(line) for line in f]
            self.assertEqual(calls, [[root, "dpkg", "--add-architecture", "i386"]])
        finally:
            for d in (root, tools):
                if os.path.realpath(d).startswith(paths.build_dir() + os.sep):
                    shutil.rmtree(d, ignore_errors=True)

    def test_pcspkr_blacklist_file_ships_and_stays_installed(self):
        conf = os.path.join(paths.CONFIG, "files", "common", "etc", "modprobe.d", "blacklist-nfua-pcspkr.conf")
        self.assertTrue(os.path.isfile(conf))
        with open(conf, encoding="utf-8") as f:
            lines = [l.strip() for l in f if l.strip() and not l.strip().startswith("#")]
        self.assertEqual(lines, ["blacklist pcspkr", "blacklist snd_pcsp"])
        with open(os.path.join(paths.CONFIG, "hooks", "10-files.sh"), encoding="utf-8") as f:
            hook10 = f.read()
        self.assertIn('cp -r --no-preserve=ownership "$NFUA_ISO_CONFIG/files/common/." "$root/"', hook10)
        self.assertNotIn("modprobe.d", hook10)
        with open(os.path.join(LIVE, "usr", "libexec", "nfua-live", "install-step"), encoding="utf-8") as f:
            self.assertNotIn("pcspkr", f.read())

    def test_m159_network_manager_and_netplan_files_staged_with_mode(self):
        import shutil
        import stat
        import subprocess
        import tempfile
        nm_conf = os.path.join(paths.CONFIG, "files", "common", "etc", "NetworkManager", "conf.d",
                               "10-globally-managed-devices.conf")
        netplan_yaml = os.path.join(paths.CONFIG, "files", "common", "etc", "netplan",
                                    "01-network-manager-all.yaml")
        self.assertTrue(os.path.isfile(nm_conf))
        self.assertTrue(os.path.isfile(netplan_yaml))
        with open(nm_conf, encoding="utf-8") as f:
            self.assertEqual(f.read().strip(), "[keyfile]\nunmanaged-devices=none")
        np_doc = _yaml(netplan_yaml)
        self.assertEqual(np_doc, {"network": {"version": 2, "renderer": "NetworkManager"}})

        os.makedirs(paths.sub("tmp"), exist_ok=True)
        root = tempfile.mkdtemp(prefix="mmdebstrap.nfuatest-", dir=paths.sub("tmp"))
        try:
            os.makedirs(os.path.join(root, "etc"), exist_ok=True)
            env = {"PATH": "/usr/bin:/bin", "LANG": "C",
                   "NFUA_ISO_CONFIG": paths.CONFIG, "NFUA_ISO_BUILD": paths.build_dir()}
            r = subprocess.run(["sh", os.path.join(paths.CONFIG, "hooks", "10-files.sh"), root],
                               env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            staged_nm = os.path.join(root, "etc", "NetworkManager", "conf.d", "10-globally-managed-devices.conf")
            staged_np = os.path.join(root, "etc", "netplan", "01-network-manager-all.yaml")
            self.assertTrue(os.path.isfile(staged_nm))
            self.assertTrue(os.path.isfile(staged_np))
            self.assertEqual(stat.S_IMODE(os.stat(staged_np).st_mode), 0o600)
            with open(staged_nm, encoding="utf-8") as f:
                self.assertEqual(f.read().strip(), "[keyfile]\nunmanaged-devices=none")
            self.assertEqual(_yaml(staged_np), {"network": {"version": 2, "renderer": "NetworkManager"}})
        finally:
            if os.path.realpath(root).startswith(paths.build_dir() + os.sep):
                shutil.rmtree(root, ignore_errors=True)


LIVE = os.path.join(paths.REPO, "debs", "nfua-live")
CAL = os.path.join(paths.REPO, "debs", "nfua-calamares-settings", "etc", "calamares")


def _yaml(path):
    import yaml                       # python3-yaml (the archive's); Calamares configs are YAML
    with open(path) as f:
        return yaml.safe_load(f)


class Installer(unittest.TestCase):
    def test_every_configured_module_has_its_file(self):
        st = _yaml(os.path.join(CAL, "settings.conf"))
        inst = {i["id"]: i["config"] for i in st["instances"]}
        self.assertEqual(st["branding"], "nfua")
        self.assertTrue(os.path.isfile(os.path.join(CAL, "branding", "nfua", "branding.desc")))
        needs_conf = {"welcome", "locale", "keyboard", "partition", "mount", "unpackfs", "machineid",
                      "fstab", "users", "displaymanager", "initramfs", "grubcfg", "bootloader",
                      "finished"}
        self.assertFalse(os.path.exists(os.path.join(CAL, "modules", "luksbootkeyfile.conf")))
        part = _yaml(os.path.join(CAL, "modules", "partition.conf"))
        self.assertIs(part.get("enableLuksAutomatedPartitioning"), False)
        u = _yaml(os.path.join(CAL, "modules", "users.conf"))
        self.assertIn("empower", u["user"]["forbidden_names"])
        for phase in st["sequence"]:
            for mod in list(phase.values())[0]:
                name, _, inst_id = mod.partition("@")
                conf = inst[inst_id] if inst_id else name + ".conf"
                if inst_id or name in needs_conf:
                    self.assertTrue(os.path.isfile(os.path.join(CAL, "modules", conf)), conf)

    def test_layout_is_the_agreed_one(self):
        m = _yaml(os.path.join(CAL, "modules", "mount.conf"))
        subs = {s["subvolume"]: s["mountPoint"] for s in m["btrfsSubvolumes"]}
        self.assertEqual(subs, {"/@": "/", "/@home": "/home", "/@log": "/var/log",
                                "/@restore": "/var/lib/nfua-restore/snapshots"})
        self.assertEqual(m["btrfsSwapSubvol"], "/@swap")
        btrfs = [o for o in m["mountOptions"] if o["filesystem"] == "btrfs"][0]["options"]
        self.assertIn("noatime", btrfs)
        self.assertIn("compress=zstd:1", btrfs)
        p = _yaml(os.path.join(CAL, "modules", "partition.conf"))
        self.assertEqual(p["defaultFileSystemType"], "btrfs")
        self.assertEqual([x["mountPoint"] for x in p["partitionLayout"]], ["/"])
        b = _yaml(os.path.join(CAL, "modules", "bootloader.conf"))
        self.assertEqual(b["efiBootloaderId"], "ubuntu")      # the signed GRUB's prefix

    def test_shell_steps_exist_and_parse(self):
        step = os.path.join(LIVE, "usr", "libexec", "nfua-live", "install-step")
        for n in os.listdir(os.path.join(CAL, "modules")):
            if n.startswith("shellprocess-"):
                cmd = _yaml(os.path.join(CAL, "modules", n))["script"][0]["command"]
                self.assertTrue(cmd.startswith("/usr/libexec/nfua-live/install-step "), cmd)
                self.assertIn(cmd.split()[1], ("espcheck", "clock", "bootpkg", "removelive", "gpudriver", "defaults",
                                               "finish"))
        import subprocess
        for f in os.listdir(os.path.dirname(step)):
            p = os.path.join(os.path.dirname(step), f)
            self.assertEqual(subprocess.call(["sh", "-n", p]), 0, f)
            self.assertTrue(os.access(p, os.X_OK), f)

    def test_install_step_refuses_a_wrong_target(self):
        import subprocess
        step = os.path.join(LIVE, "usr", "libexec", "nfua-live", "install-step")
        for st in ("finish", "defaults", "gpudriver", "gpudriver-plan", "clock"):
            for bad in ("/", "", paths.build_dir(), "/tmp/other"):
                r = subprocess.run(["sh", step, st, bad], capture_output=True, text=True)
                self.assertNotEqual(r.returncode, 0, bad)
                self.assertIn("refusing target", r.stderr)

    def test_fstab_rewrite_gives_subvol_by_name(self):
        import re
        with open(os.path.join(LIVE, "usr", "libexec", "nfua-live", "install-step")) as f:
            m = re.search(r"sed -i -E '(s/[^']+/g)'", f.read())
        self.assertTrue(m)
        line = "UUID=x / btrfs subvol=/@,noatime 0 0\nUUID=x /home btrfs subvol=/@home,noatime 0 0"
        import subprocess
        out = subprocess.run(["sed", "-E", m.group(1)], input=line, capture_output=True, text=True).stdout
        self.assertIn("subvol=@,", out)
        self.assertIn("subvol=@home,", out)
        self.assertNotIn("subvol=/", out)


# Stand-ins for the finish step's firmware and disk tools (tests only; one JSON file holds the
# fake firmware entries and disks, every call is logged). Nothing here reaches real firmware.
STANDIN = r"""#!/usr/bin/python3 -I
import json, os, sys
cfg = os.environ["NFUA_STANDIN"]
with open(cfg) as f:
    st = json.load(f)
tool, a = os.path.basename(sys.argv[0]), sys.argv[1:]
with open(cfg + ".log", "a") as f:
    f.write(json.dumps([tool] + a) + "\n")
def save():
    with open(cfg, "w") as f:
        json.dump(st, f)
if tool == "findmnt" and "UUID" in a:       # findmnt -no UUID <target root>
    print(st.get("rootuuid", ""))
elif tool == "findmnt":                     # findmnt -no SOURCE <dir>
    print(st["mounted"])
elif tool == "lsblk" and "LABEL" in a:      # lsblk -dno LABEL <part>
    print(st.get("labels", {}).get(a[-1], ""))
elif tool == "lsblk":                       # lsblk -no PKNAME <part>
    print(st["parts"][a[-1]]["disk"])
elif tool == "blkid" and a[0] == "-U":      # blkid -U <file system uuid>
    if a[1] not in st.get("uuids", {}):
        sys.exit(2)
    print(st["uuids"][a[1]])
elif tool == "blkid":                       # blkid -s PARTUUID -o value <part>
    v = st["parts"][a[-1]]["partuuid"]
    if v:
        print(v)
    else:
        sys.exit(2)
elif tool == "efibootmgr":
    if a == ["-v"]:
        for e in st["entries"]:
            print("Boot%s%s %s\t%s" % (e["id"], "*" if e["active"] else " ", e["label"], e["path"]))
    elif "-B" in a:
        n = a[a.index("-b") + 1]
        st["entries"] = [e for e in st["entries"] if e["id"] != n]
        save()
    elif "-c" in a:
        if os.environ.get("NFUA_EFI_CREATE_FAIL"):        # locked or full NVRAM
            sys.exit("Could not prepare Boot variable: No space left on device")
        disk, num = a[a.index("-d") + 1], a[a.index("-p") + 1]
        part = [p for p, v in st["parts"].items() if v["disk"] == disk[5:] and v["num"] == num][0]
        u = st["parts"][part]["partuuid"]
        hd = "HD(%s,MBR,0x%x,0x800,0x100000)" % (num, int(u[:8], 16)) if len(u) == 11 \
            else "HD(%s,GPT,%s,0x800,0x100000)" % (num, u)
        st["next"] = st.get("next", 0x100) + 1          # fresh numbers: a replaced id never returns
        st["entries"].append({"id": "%04X" % st["next"], "active": True,
                              "label": a[a.index("-L") + 1], "path": hd + "/" + a[a.index("-l") + 1]})
        save()
    else:
        sys.exit("efibootmgr stand-in: unexpected %r" % a)
"""
SHIM = "\\EFI\\ubuntu\\shimx64.efi"
OTHER = "a1a1a1a1-0000-4000-8000-00000000000a"    # the other system's disk (vda)
THIRD = "c3c3c3c3-0000-4000-8000-00000000000c"    # a second NFUA OS on the other disk (vda2)
OURS = "b2b2b2b2-0000-4000-8000-00000000000b"     # the target EFI partition (vdb1)


def _gpt(n, u, f):
    return "HD(%d,GPT,%s,0x800,0x100000)/%s" % (n, u, f)


class EfiFinish(unittest.TestCase):
    """install-step finish on a UEFI machine with two disks: only the target EFI partition's
    entries and fallback loader are ours to replace."""

    def setUp(self):
        import shutil
        import tempfile
        self.root = tempfile.mkdtemp(prefix="calamares-root-nfuatest-", dir="/tmp")
        self.tools = tempfile.mkdtemp(prefix="nfua-iso-efi-", dir=paths.build_dir())
        for d in ("etc", "boot/efi/EFI/ubuntu"):
            os.makedirs(os.path.join(self.root, d))
        with open(os.path.join(self.root, "etc/fstab"), "w") as f:
            f.write("UUID=x / btrfs subvol=/@,noatime 0 0\n")
        self.esp = os.path.join(self.root, "boot/efi")
        for n, data in (("shimx64.efi", b"new shim"), ("grubx64.efi", b"new grub"), ("mmx64.efi", b"mok")):
            with open(os.path.join(self.esp, "EFI/ubuntu", n), "wb") as f:
                f.write(data)
        with open(os.path.join(self.esp, "EFI/ubuntu/BOOTX64.CSV"), "wb") as f:
            f.write("﻿shimx64.efi,Other system,,This is the boot entry for another system\n".encode("utf-16-le"))
        self.bin = os.path.join(self.tools, "bin")
        os.makedirs(self.bin)
        for t in ("efibootmgr", "blkid", "findmnt", "lsblk"):
            with open(os.path.join(self.bin, t), "w") as f:
                f.write(STANDIN)
            os.chmod(os.path.join(self.bin, t), 0o755)
        self.sys = os.path.join(self.tools, "sys")
        os.makedirs(os.path.join(self.sys, "firmware/efi"))
        for part, num in (("vda1", 1), ("vdb1", 1), ("vda2", 2)):
            os.makedirs(os.path.join(self.sys, "class/block", part))
            with open(os.path.join(self.sys, "class/block", part, "partition"), "w") as f:
                f.write("%d\n" % num)
        self.cfg = os.path.join(self.tools, "standin.json")
        self.path = self.bin + ":/usr/bin:/bin"
        for t in ("efibootmgr", "blkid", "findmnt", "lsblk"):    # never the real tools
            self.assertEqual(shutil.which(t, path=self.path), os.path.join(self.bin, t))

    def tearDown(self):
        import shutil
        for d, pre in ((self.root, "/tmp/calamares-root-nfuatest-"), (self.tools, paths.build_dir())):
            if d.startswith(pre):
                shutil.rmtree(d, ignore_errors=True)

    def state(self, entries, ours_uuid=OURS, other_uuid=OTHER):
        st = {"mounted": "/dev/vdb1",
              "parts": {"/dev/vda1": {"disk": "vda", "num": "1", "partuuid": other_uuid},
                        "/dev/vda2": {"disk": "vda", "num": "2", "partuuid": THIRD},
                        "/dev/vdb1": {"disk": "vdb", "num": "1", "partuuid": ours_uuid}},
              "entries": [dict(zip(("id", "active", "label", "path"), e)) for e in entries]}
        import json
        with open(self.cfg, "w") as f:
            json.dump(st, f)

    def run_finish(self, **extra):
        import json
        import subprocess
        step = os.path.join(LIVE, "usr", "libexec", "nfua-live", "install-step")
        env = {"PATH": self.path, "LANG": "C", "NFUA_INSTALL_SYS": self.sys, "NFUA_STANDIN": self.cfg}
        env.update(extra)
        r = subprocess.run(["sh", step, "finish", self.root], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.cfg) as f:
            return {e["id"]: e for e in json.load(f)["entries"]}, r.stderr

    def created(self):
        import json
        if not os.path.exists(self.cfg + ".log"):
            return []
        with open(self.cfg + ".log") as f:
            return [c for c in map(json.loads, f) if c[0] == "efibootmgr" and "-c" in c]

    def test_only_entries_on_the_target_esp_are_replaced(self):
        self.state([
            ("0000", True, "Other system", _gpt(1, OTHER, SHIM)),                  # other disk: keep
            ("0001", True, "NFUA OS", _gpt(2, THIRD, SHIM)),                 # other NFUA OS: keep
            ("0002", True, "NFUA OS", _gpt(1, OURS.upper(), SHIM)),          # grub-install's: replace
            ("0003", False, "Old", "HD(1,GPT,%s,0x800,0x100000)/File(%s)" % (OURS, SHIM)),  # replace
            ("0004", True, "NFUA OS", _gpt(1, OURS, "\\EFI\\BOOT\\BOOTX64.EFI")),  # our name: replace
            ("0005", True, "Firmware tool", _gpt(1, OURS, "\\EFI\\tools\\tool.efi")),  # keep
            ("0006", True, "Network boot", "PciRoot(0x0)/Pci(0x3,0x0)/MAC(525400123456,1)"),  # keep
        ])
        left, _ = self.run_finish()
        for keep in ("0000", "0001", "0005", "0006"):
            self.assertIn(keep, left)
        self.assertEqual(left["0000"]["path"], _gpt(1, OTHER, SHIM))
        for gone in ("0002", "0003", "0004"):
            self.assertNotIn(gone, left)
        mine = [e for e in left.values() if OURS in e["path"].lower() and e["label"] == "NFUA OS"]
        self.assertEqual(len(mine), 1)
        self.assertTrue(mine[0]["path"].endswith(SHIM))
        self.assertEqual(len(self.created()), 1)
        self.assertIn("/dev/vdb", self.created()[0])

    def test_mbr_disk_matches_signature_and_partition(self):
        self.state([
            ("0000", True, "Other system", "HD(1,MBR,0xa1b2c3,0x800,0x100000)/" + SHIM),      # other disk
            ("0001", True, "NFUA OS", "HD(2,MBR,0x0a0b0c0d,0x800,0x100000)/" + SHIM),   # same disk, part 2
            ("0002", True, "NFUA OS", "HD(1,MBR,0xa0b0c0d,0x800,0x100000)/" + SHIM),    # ours
        ], ours_uuid="0a0b0c0d-01", other_uuid="00a1b2c3-01")
        left, _ = self.run_finish()
        self.assertIn("0000", left)
        self.assertIn("0001", left)
        self.assertNotIn("0002", left)
        self.assertEqual(sum(1 for e in left.values() if e["path"].startswith("HD(1,MBR,0xa0b0c0d,")), 1)

    def test_no_partuuid_changes_no_firmware_entry(self):
        self.state([("0000", True, "Other system", _gpt(1, OTHER, SHIM)),
                    ("0001", True, "NFUA OS", _gpt(1, OURS, SHIM))], ours_uuid="")
        left, err = self.run_finish()
        self.assertEqual(sorted(left), ["0000", "0001"])
        self.assertEqual(self.created(), [])
        self.assertIn("no PARTUUID", err)

    def esp_on(self, dev, sysname, files, part):
        """The target EFI partition is DEV (a device path the stand-ins know), its sysfs entry
        SYSNAME holds FILES ({relative path: text}); PART = its stand-in disk / number / PARTUUID."""
        d = os.path.join(self.sys, "class/block", sysname)
        os.makedirs(d, exist_ok=True)
        for rel, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
            with open(os.path.join(d, rel), "w") as f:
                f.write(text)
        import json
        with open(self.cfg) as f:
            st = json.load(f)
        st["mounted"] = dev
        st["parts"][dev] = part
        with open(self.cfg, "w") as f:
            json.dump(st, f)

    def test_multipath_esp_gets_its_number_from_the_dm_uuid(self):
        # /dev/mapper/NAME is a link to dm-N; a kpartx / multipath partition has no `partition`
        # file in sysfs, its dm/uuid starts with "partN-"
        dev = os.path.join(self.tools, "dev")
        os.makedirs(os.path.join(dev, "mapper"))
        open(os.path.join(dev, "dm-3"), "w").close()
        link = os.path.join(dev, "mapper", "mpatha-part1")
        os.symlink("../dm-3", link)
        self.state([("0000", True, "Other system", _gpt(1, OTHER, SHIM)),
                    ("0002", True, "NFUA OS", _gpt(1, OURS, SHIM))])                # grub-install's
        self.esp_on(link, "dm-3", {"dm/uuid": "part1-mpath-3600a0b8000000000000000000000001\n",
                                    "dm/name": "mpatha-part1\n"},
                    {"disk": "dm-0", "num": "1", "partuuid": OURS})
        left, err = self.run_finish()
        self.assertIn("0000", left)
        self.assertNotIn("0002", left)
        self.assertEqual([c[c.index("-d") + 1:c.index("-p") + 2] for c in self.created()],
                         [["/dev/dm-0", "-p", "1"]])
        self.assertEqual(self._read("EFI/BOOT/BOOTX64.EFI"), b"new shim")

    def test_esp_without_a_partition_number_changes_no_entry(self):
        # a whole loop device, a dm device that is no partition (LVM): no number, no disk to name
        for dev, sysname, files in (("/dev/loop0", "loop0", {"size": "1024\n"}),
                                    ("/dev/dm-5", "dm-5", {"dm/uuid": "LVM-abcdef\n"})):
            with self.subTest(dev=dev):
                self.state([("0002", True, "NFUA OS", _gpt(1, OURS, SHIM))])
                self.esp_on(dev, sysname, files, {"disk": "", "num": "", "partuuid": ""})
                if os.path.exists(self.cfg + ".log"):
                    os.remove(self.cfg + ".log")
                left, err = self.run_finish()                    # exit 0: the install goes on
                self.assertEqual(sorted(left), ["0002"])
                self.assertEqual(self.created(), [])
                self.assertIn("no disk and partition number", err)
                self.assertEqual(self._read("EFI/BOOT/BOOTX64.EFI"), b"new shim")

    def test_loop_partition_has_its_number(self):
        self.state([("0002", True, "NFUA OS", _gpt(1, OURS, SHIM))])
        self.esp_on("/dev/loop0p1", "loop0p1", {"partition": "1\n"}, {"disk": "loop0", "num": "1", "partuuid": OURS})
        left, _ = self.run_finish()
        self.assertNotIn("0002", left)
        self.assertEqual(len(self.created()), 1)
        self.assertIn("/dev/loop0", self.created()[0])

    def test_firmware_refusing_the_entry_keeps_the_old_ones(self):
        # locked or full NVRAM: efibootmgr -c fails after the fallback loader is written; the
        # install goes on and grub-install's entry (the only one that boots us) is not dropped
        self.state([("0000", True, "Other system", _gpt(1, OTHER, SHIM)),
                    ("0002", True, "NFUA OS", _gpt(1, OURS, SHIM))])
        left, err = self.run_finish(NFUA_EFI_CREATE_FAIL="1")
        self.assertEqual(sorted(left), ["0000", "0002"])
        self.assertIn("did not take", err)
        self.assertEqual(self._read("EFI/BOOT/BOOTX64.EFI"), b"new shim")
        import json
        with open(self.cfg + ".log") as f:
            self.assertFalse([c for c in map(json.loads, f) if c[0] == "efibootmgr" and "-B" in c])

    def _read(self, *p):
        with open(os.path.join(self.esp, *p), "rb") as f:
            return f.read()

    def _put(self, data, *p):
        os.makedirs(os.path.join(self.esp, *p[:-1]), exist_ok=True)
        with open(os.path.join(self.esp, *p), "wb") as f:
            f.write(data)

    def test_fallback_written_on_a_fresh_esp(self):
        self.state([])
        self.run_finish()
        self.assertEqual(self._read("EFI/BOOT/BOOTX64.EFI"), b"new shim")
        self.assertEqual(self._read("EFI/BOOT/grubx64.efi"), b"new grub")
        self.assertEqual(self._read("EFI/BOOT/mmx64.efi"), b"mok")
        import hashlib
        self.assertEqual(self._read("EFI/BOOT/nfua-os-fallback.sha256").split()[0].decode(),
                         hashlib.sha256(b"new shim").hexdigest())
        self.assertIn("NFUA OS", self._read("EFI/ubuntu/BOOTX64.CSV").decode("utf-16"))

    def test_other_systems_fallback_is_left_alone(self):
        for folder, name in (("BOOT", "BOOTX64.EFI"), ("Boot", "bootx64.efi")):
            with self.subTest(folder=folder):
                import shutil
                shutil.rmtree(os.path.join(self.esp, "EFI", folder), ignore_errors=True)
                self._put(b"other loader", "EFI", folder, name)
                self._put(b"other grub", "EFI", folder, "grubx64.efi")
                self.state([])
                _, err = self.run_finish()
                self.assertEqual(self._read("EFI", folder, name), b"other loader")
                self.assertEqual(self._read("EFI", folder, "grubx64.efi"), b"other grub")
                self.assertEqual(sorted(os.listdir(os.path.join(self.esp, "EFI"))), [folder, "ubuntu"])
                self.assertEqual(sorted(os.listdir(os.path.join(self.esp, "EFI", folder))), sorted([name, "grubx64.efi"]))
                self.assertIn("belongs to another system", err)
                shutil.rmtree(os.path.join(self.esp, "EFI", folder))

    def test_own_fallback_is_updated_unless_replaced_since(self):
        import hashlib
        old = hashlib.sha256(b"old shim").hexdigest()
        self._put(b"old shim", "EFI", "BOOT", "BOOTX64.EFI")
        self._put((old + "  BOOTX64.EFI\n").encode(), "EFI", "BOOT", "nfua-os-fallback.sha256")
        self.state([])
        self.run_finish()
        self.assertEqual(self._read("EFI/BOOT/BOOTX64.EFI"), b"new shim")
        self.assertEqual(self._read("EFI/BOOT/nfua-os-fallback.sha256").split()[0].decode(),
                         hashlib.sha256(b"new shim").hexdigest())
        # another system took the fallback path over since: the stale mark no longer counts
        self._put(b"other loader", "EFI", "BOOT", "BOOTX64.EFI")
        _, err = self.run_finish()
        self.assertEqual(self._read("EFI/BOOT/BOOTX64.EFI"), b"other loader")
        self.assertIn("belongs to another system", err)


OTHER_FS = "0d0d0d0d-0000-4000-8000-00000000000d"  # the other system's root file system (vda2)
STUB = "search.fs_uuid %s root hd0,gpt2\nset prefix=($root)'/boot/grub'\nconfigfile $prefix/grub.cfg\n"
DIALOG = """#!/bin/sh
printf '%s\\n--\\n%s\\n' "$1" "$2" > "$NFUA_STANDIN.dialog"
exit "${NFUA_DIALOG_RC:-0}"
"""


class EspCheck(unittest.TestCase):
    """install-step espcheck (right after mount, before anything is copied): another system's
    EFI/ubuntu folder on the target EFI partition gets a warning the user answers; continue is
    the default, stop ends the install before anything reaches the EFI partition."""
    setUp_efi, tearDown, state = EfiFinish.setUp, EfiFinish.tearDown, EfiFinish.state

    def setUp(self):
        import shutil
        self.setUp_efi()
        shutil.rmtree(os.path.join(self.root, "etc"))          # nothing copied yet at this point
        self.ub = os.path.join(self.esp, "EFI", "ubuntu")
        with open(os.path.join(self.ub, "grub.cfg"), "w") as f:
            f.write(STUB % OTHER_FS)
        self.dialog = os.path.join(self.tools, "dialog")
        with open(self.dialog, "w") as f:
            f.write(DIALOG)
        os.chmod(self.dialog, 0o755)

    def check(self, uuids=None, rc=0, rootuuid="e5e5e5e5-0000-4000-8000-00000000000e", efi=True):
        import json
        import shutil
        import subprocess
        self.state([])
        with open(self.cfg) as f:
            st = json.load(f)
        st.update(rootuuid=rootuuid, labels={"/dev/vda2": "Other"},
                  uuids={OTHER_FS: "/dev/vda2"} if uuids is None else uuids)
        with open(self.cfg, "w") as f:
            json.dump(st, f)
        if not efi:
            shutil.rmtree(os.path.join(self.sys, "firmware"))
        before = self.tree(self.esp)
        step = os.path.join(LIVE, "usr", "libexec", "nfua-live", "install-step")
        env = {"PATH": self.path, "LANG": "C", "NFUA_INSTALL_SYS": self.sys, "NFUA_STANDIN": self.cfg,
               "NFUA_INSTALL_DIALOG": self.dialog, "NFUA_DIALOG_RC": str(rc)}
        r = subprocess.run(["sh", step, "espcheck", self.root], env=env, capture_output=True, text=True)
        self.assertEqual(self.tree(self.esp), before, "espcheck never writes to the EFI partition")
        shown = None
        if os.path.exists(self.cfg + ".dialog"):
            with open(self.cfg + ".dialog") as f:
                shown = f.read()
        return r, shown

    @staticmethod
    def tree(top):
        out = {}
        for d, _dirs, files in os.walk(top):
            for n in files:
                with open(os.path.join(d, n), "rb") as f:
                    out[os.path.relpath(os.path.join(d, n), top)] = f.read()
        return out

    def backup(self):
        return os.path.join(self.root, "var/backups/nfua-install/EFI-ubuntu-before-install")

    def test_another_systems_folder_warns_and_continue_is_the_default(self):
        r, shown = self.check()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIsNotNone(shown, "the warning is shown")
        title, text = shown.split("\n--\n")
        self.assertEqual(title, "This EFI partition is shared with another system")
        for part in ("/dev/vdb1", "EFI/ubuntu", '/dev/vda2, label "Other"',
                     "start through NFUA OS's boot menu", "takes the folder back",
                     "updates its boot loader (GRUB)", "Manual partitioning", "/var/backups/nfua-install"):
            self.assertIn(part, text)
        self.assertIn("warning shown", r.stdout)
        # the other system's folder is kept on the target before grub-install replaces it
        self.assertEqual(self.tree(self.backup()), self.tree(self.ub))

    def test_stop_ends_the_install_before_the_efi_partition_is_touched(self):
        r, shown = self.check(rc=3)
        self.assertIsNotNone(shown)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("stopped at the user's choice", r.stderr)
        self.assertIn("Nothing was written to it", r.stderr)
        self.assertFalse(os.path.exists(self.backup()))

    def test_no_window_is_not_a_refusal(self):
        r, shown = self.check(rc=4)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("could not be shown", r.stderr)

    def test_no_warning_for_a_leftover_folder_or_a_free_partition(self):
        # the stub points at a file system no disk has any more (that system was removed)
        r, shown = self.check(uuids={})
        self.assertEqual((r.returncode, shown), (0, None), r.stderr)
        self.assertIn("no other system's boot files", r.stdout)
        # the stub points at the target itself
        r, shown = self.check(rootuuid=OTHER_FS)
        self.assertEqual((r.returncode, shown), (0, None), r.stderr)
        # an empty folder, then none at all, then a BIOS machine: nothing to say
        for n in os.listdir(self.ub):
            os.remove(os.path.join(self.ub, n))
        r, shown = self.check()
        self.assertEqual((r.returncode, shown), (0, None), r.stderr)
        os.rmdir(self.ub)
        r, shown = self.check()
        self.assertEqual((r.returncode, shown), (0, None), r.stderr)
        r, shown = self.check(efi=False)
        self.assertEqual((r.returncode, shown), (0, None), r.stderr)
        self.assertFalse(os.path.exists(self.backup()))

    def test_unplaceable_owner_still_warns(self):
        # encrypted system (its file system is hidden), then boot files without a GRUB stub
        with open(os.path.join(self.ub, "grub.cfg"), "w") as f:
            f.write("cryptomount -u 0d0d0d0d000040008000000000000000\n" + STUB % OTHER_FS)
        r, shown = self.check(uuids={})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("its partition could not be found out", shown)
        os.remove(self.cfg + ".dialog")
        os.remove(os.path.join(self.ub, "grub.cfg"))
        r, shown = self.check(uuids={})
        self.assertIn("its partition could not be found out", shown)

    def test_folder_name_without_case(self):
        os.rename(self.ub, os.path.join(self.esp, "EFI", "Ubuntu"))
        self.ub = os.path.join(self.esp, "EFI", "Ubuntu")
        r, shown = self.check()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIsNotNone(shown)

    def test_runs_after_mount_before_anything_is_copied(self):
        st = _yaml(os.path.join(CAL, "settings.conf"))
        execs = [m for phase in st["sequence"] for k, mods in phase.items() if k == "exec" for m in mods]
        i = execs.index("shellprocess@nfua-espcheck")
        self.assertEqual(execs[i - 1], "mount")
        self.assertEqual(execs[i + 1], "unpackfs")
        self.assertLess(i, execs.index("bootloader"))
        conf = _yaml(os.path.join(CAL, "modules", "shellprocess-nfua-espcheck.conf"))
        self.assertTrue(conf["dontChroot"])
        self.assertGreaterEqual(conf["timeout"], 3600)          # the warning may stay open a while


class InstallWarning(unittest.TestCase):
    """The warning window: the GTK one, xmessage when it cannot show; only an explicit Stop stops."""

    def test_window_script_without_a_display_says_so(self):
        import subprocess
        py = os.path.join(LIVE, "usr", "share", "nfua-live", "install-warning.py")
        r = subprocess.run(["python3", "-I", py, "t", "x"], env={"PATH": "/usr/bin:/bin", "LANG": "C"},
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 4, r.stderr)
        r_bad = subprocess.run(["python3", "-I", py, "t"], env={"PATH": "/usr/bin:/bin", "LANG": "C"},
                               capture_output=True, text=True, timeout=60)
        self.assertEqual(r_bad.returncode, 4, r_bad.stderr)

    def test_window_script_gtk_polish_and_css(self):
        import importlib.util
        py = os.path.join(LIVE, "usr", "share", "nfua-live", "install-warning.py")
        old_dwb = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            spec = importlib.util.spec_from_file_location("nfua_iso_test_install_warning", py)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        finally:
            sys.dont_write_bytecode = old_dwb
        self.assertEqual((mod.CONTINUE, mod.STOP), (0, 3))
        with open(py, encoding="utf-8") as f:
            src = f.read()
        self.assertIn("gtk-button-images", src)
        self.assertIn("set_always_show_image(False)", src)
        self.assertIn("#202020", src)
        self.assertIn("#0078d7", src)
        try:
            import gi
            gi.require_version("Gtk", "3.0")
            from gi.repository import Gtk
        except Exception:
            self.skipTest("GTK3 GI bindings not installed")
        provider = Gtk.CssProvider()
        errors = []
        provider.connect("parsing-error", lambda _p, _sec, err: errors.append(err.message))
        provider.load_from_data(mod.CSS)
        self.assertEqual(errors, [])

    def test_wrapper_answers(self):
        import subprocess
        import tempfile
        wrap = os.path.join(LIVE, "usr", "libexec", "nfua-live", "install-warning")
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as t:
            for tool in ("python3", "xmessage"):
                with open(os.path.join(t, tool), "w") as f:
                    f.write('#!/bin/sh\necho "$0 $*" >> "%s/log"\nexit "${RC_%s:-0}"\n' % (t, tool.upper().replace("3", "")))
                os.chmod(os.path.join(t, tool), 0o755)
            for py, xm, want, xm_called in (("0", "3", 0, False), ("3", "0", 3, False),
                                            ("4", "3", 3, True), ("4", "0", 0, True), ("1", "1", 0, True)):
                if os.path.exists(os.path.join(t, "log")):
                    os.remove(os.path.join(t, "log"))
                r = subprocess.run(["sh", wrap, "Title", "Text"], capture_output=True, text=True,
                                   env={"PATH": t + ":/usr/bin:/bin", "RC_PYTHON": py, "RC_XMESSAGE": xm})
                self.assertEqual(r.returncode, want, (py, xm))
                with open(os.path.join(t, "log")) as f:
                    self.assertEqual("xmessage" in f.read(), xm_called, (py, xm))

    def test_nvidia_secure_boot_or_pascal_banner(self):
        import importlib.util
        import subprocess
        import tempfile
        py = os.path.join(LIVE, "usr", "share", "nfua-live", "install-warning.py")
        wrap = os.path.join(LIVE, "usr", "libexec", "nfua-live", "install-warning")
        with open(os.path.join(LIVE, "usr", "libexec", "nfua-live", "session-start"), encoding="utf-8") as f:
            self.assertIn("install-warning --check-nvidia", f.read())
        old_dwb = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            spec = importlib.util.spec_from_file_location("nfua_iso_test_install_warning_nv", py)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        finally:
            sys.dont_write_bytecode = old_dwb
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as t:
            dev = os.path.join(t, "bus/pci/devices/0000:01:00.0")
            os.makedirs(dev)
            _write(os.path.join(dev, "vendor"), "0x10de\n")
            _write(os.path.join(dev, "class"), "0x030000\n")
            _write(os.path.join(dev, "device"), "0x1b80\n")
            live_std = os.path.join(t, "live-std")
            live_nv = os.path.join(t, "live-nv")
            os.makedirs(live_std)
            os.makedirs(live_nv)
            _write(os.path.join(live_nv, "remove-nvidia.list"), "nvidia-driver-595-open\n")
            cmd_norm = os.path.join(t, "cmdline-normal")
            cmd_free = os.path.join(t, "cmdline-freegpu")
            _write(cmd_norm, "BOOT_IMAGE=/casper/vmlinuz boot=casper quiet splash ---\n")
            _write(cmd_free, "BOOT_IMAGE=/casper/vmlinuz boot=casper nfua.freegpu quiet splash ---\n")

            # Standard ISO (no remove-nvidia.list): NEVER triggers banner or --check-nvidia
            self.assertEqual(mod.nvidia_pci_warnings(sys_root=t, live_dir=live_std, cmdline_path=cmd_norm), [])
            self.assertIsNone(mod.nvidia_banner_text(sys_root=t, live_dir=live_std, cmdline_path=cmd_norm))
            # nfua.freegpu active: NEVER triggers banner even on NVIDIA ISO
            self.assertEqual(mod.nvidia_pci_warnings(sys_root=t, live_dir=live_nv, cmdline_path=cmd_free), [])
            self.assertIsNone(mod.nvidia_banner_text(sys_root=t, live_dir=live_nv, cmdline_path=cmd_free))

            # NVIDIA ISO without nfua.freegpu and unbound GPU -> banner triggers
            warnings = mod.nvidia_pci_warnings(sys_root=t, live_dir=live_nv, cmdline_path=cmd_norm)
            self.assertEqual(warnings, [("0000:01:00.0", None)])
            title, banner = mod.nvidia_banner_text(sys_root=t, live_dir=live_nv, cmdline_path=cmd_norm)
            self.assertIn("NVIDIA", title)
            self.assertIn("Secure Boot", banner)
            self.assertIn("MOK", banner)
            self.assertIn("GTX 10-series", banner)
            # With NVIDIA unbound and no DISPLAY, --check-nvidia tries to display dialog and returns 4
            env_nv = {
                "PATH": "/usr/bin:/bin", "LANG": "C",
                "NFUA_INSTALL_SYS": t, "NFUA_INSTALL_LIVE": live_nv, "NFUA_INSTALL_CMDLINE": cmd_norm,
            }
            r = subprocess.run(["python3", "-I", py, "--check-nvidia"], env=env_nv,
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 4, r.stderr)
            # Verify wrapper `install-warning --check-nvidia` passes "$@" (1 arg) and returns 4 without bogus xmessage
            fake_bin = os.path.join(t, "bin")
            os.makedirs(fake_bin)
            _write(os.path.join(fake_bin, "python3"),
                   f'#!/bin/sh\necho "$*" > "{t}/wrap.args"\nexit 4\n')
            _write(os.path.join(fake_bin, "xmessage"),
                   f'#!/bin/sh\necho "XMSG:$*" > "{t}/wrap.xmsg"\nexit 0\n')
            os.chmod(os.path.join(fake_bin, "python3"), 0o755)
            os.chmod(os.path.join(fake_bin, "xmessage"), 0o755)
            rw = subprocess.run(["sh", wrap, "--check-nvidia"],
                                env={"PATH": fake_bin + ":/usr/bin:/bin"}, capture_output=True, text=True)
            self.assertEqual(rw.returncode, 4)
            with open(os.path.join(t, "wrap.args")) as f:
                self.assertTrue(f.read().strip().endswith("install-warning.py --check-nvidia"))
            self.assertFalse(os.path.exists(os.path.join(t, "wrap.xmsg")))

            # When driver is nvidia, no warning is emitted and --check-nvidia exits 0 cleanly
            os.symlink("/sys/bus/pci/drivers/nvidia", os.path.join(dev, "driver"))
            self.assertEqual(mod.nvidia_pci_warnings(sys_root=t, live_dir=live_nv, cmdline_path=cmd_norm), [])
            self.assertIsNone(mod.nvidia_banner_text(sys_root=t, live_dir=live_nv, cmdline_path=cmd_norm))
            r_ok = subprocess.run(["python3", "-I", py, "--check-nvidia"], env=env_nv,
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual(r_ok.returncode, 0, r_ok.stderr)


CONFIG_FILES = os.path.join(paths.CONFIG, "files")


def _config_texts():
    """Every text file the build copies or reads from config/ (files, grub, calamares, hooks)."""
    for d, _dirs, files in os.walk(paths.CONFIG):
        for n in files:
            p = os.path.join(d, n)
            with open(p, "rb") as f:
                data = f.read()
            if b"\0" not in data[:8192]:
                yield os.path.relpath(p, paths.CONFIG), data.decode("utf-8", "replace")


class Tuning(unittest.TestCase):
    """README 5.6 / 6 / 7: this PC's tuning never ships, the live image keeps MODULES=most, our own
    NVIDIA unit files (none today) keep the GPU condition."""

    def test_no_mitigations_off_in_config_or_boot_menu(self):
        allow = gate.allow_rules()
        for rel, text in _config_texts():
            if rel == "gate-allow.txt":
                continue
            image_path = rel.split("/", 2)[2] if rel.startswith("files/") else rel
            if gate._allowed(allow, "pc-tuning", image_path):
                continue                              # the step that removes it from the target
            for _label, rx in gate.PC_TUNING_TEXT:
                self.assertIsNone(rx.search(text), rel)
        self.assertEqual([g for lab, g in allow if lab == "pc-tuning"], ["usr/libexec/nfua-live/install-step"])
        for name in ("standard", "nvidia"):
            cfg = iso.grub_cfg(config.variant(name))
            self.assertNotIn("mitigations=", cfg)
        g = _yaml(os.path.join(CAL, "modules", "grubcfg.conf"))
        self.assertNotIn("kernel_params", g)        # Calamares' default ("quiet") + what it finds
        self.assertNotIn("GRUB_CMDLINE_LINUX", g.get("defaults", {}))
        self.assertNotIn("GRUB_CMDLINE_LINUX_DEFAULT", g.get("defaults", {}))

    def test_live_image_keeps_modules_most(self):
        writer = "files/live/usr/libexec/nfua-live/install-step"     # no persistent modules override
        umask_file = "files/common/etc/initramfs-tools/conf.d/nfua-umask.conf"
        for rel, text in _config_texts():
            if rel.startswith("files/") and rel != writer:
                self.assertNotRegex(text, r"(?m)^MODULES=", rel)
            if "initramfs-tools" in rel:
                self.assertEqual(rel, umask_file)
                self.assertEqual(text.strip(), "UMASK=0077")
        self.assertFalse(os.path.exists(os.path.join(CONFIG_FILES, "common", "etc", "initramfs-tools", "conf.d", "nfua-modules.conf")))

    def test_no_pc_tuning_files_shipped(self):
        import fnmatch
        for top in ("common", "live"):
            base = os.path.join(CONFIG_FILES, top)
            for d, _dirs, files in os.walk(base):
                for n in files:
                    rel = os.path.relpath(os.path.join(d, n), base)
                    for g in gate.PC_TUNING_PATHS + gate.NVIDIA_PATHS:
                        self.assertFalse(fnmatch.fnmatch(rel, g), rel)
                    if fnmatch.fnmatch(rel, gate.NVIDIA_UNIT):
                        with open(os.path.join(d, n), "rb") as f:
                            data = f.read()
                        self.assertRegex(data, gate.NVIDIA_CONDITION, rel)
                        self.assertNotRegex(data, gate.CONDITION_RESET, rel)


HWSETUP_STANDIN = r"""import json, os, sys
with open(os.environ["NFUA_STANDIN"] + ".hwsetup", "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
print("stand-in nfua-hwsetup: wrote nothing")
sys.exit(int(os.environ.get("NFUA_HWSETUP_RC", "0")))
"""


def _block_device():
    """Any block device of this machine (only stat()ed: the step tests [ -b DEV ])."""
    import stat
    for n in sorted(os.listdir("/sys/class/block")):
        p = "/dev/" + n
        try:
            if stat.S_ISBLK(os.stat(p).st_mode):
                return p
        except OSError:
            continue
    return None


class Defaults(unittest.TestCase):
    """install-step defaults (after removelive, before initramfs / grubcfg): nfua-hwsetup's distro
    mode against the target, MODULES=dep for the installed initramfs, mitigations stay on."""

    def setUp(self):
        import json
        import tempfile
        self.root = tempfile.mkdtemp(prefix="calamares-root-nfuatest-", dir="/tmp")
        self.tools = tempfile.mkdtemp(prefix="nfua-iso-defaults-", dir=paths.build_dir())
        for d in ("etc/default/grub.d", "etc/initramfs-tools/conf.d", "usr/share/zoneinfo/Europe"):
            os.makedirs(os.path.join(self.root, d))
        self.put("etc/default/locale", 'LANG="uk_UA.UTF-8"\n')
        self.put("etc/default/grub", 'GRUB_DEFAULT=0\nGRUB_CMDLINE_LINUX_DEFAULT="quiet splash"\nGRUB_CMDLINE_LINUX=""\n')
        self.put("etc/initramfs-tools/initramfs.conf", "MODULES=most\nBUSYBOX=auto\n")
        os.symlink("/usr/share/zoneinfo/Europe/Kyiv", os.path.join(self.root, "etc/localtime"))
        self.hw = os.path.join(self.tools, "hwsetup")
        os.makedirs(self.hw)
        with open(os.path.join(self.hw, "install.py"), "w") as f:
            f.write(HWSETUP_STANDIN)
        self.proc = os.path.join(self.tools, "proc")
        os.makedirs(self.proc)
        with open(os.path.join(self.proc, "meminfo"), "w") as f:
            f.write("MemTotal:        4001236 kB\nMemFree:          123456 kB\n")
        self.bin = os.path.join(self.tools, "bin")
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "findmnt"), "w") as f:
            f.write(STANDIN)
        os.chmod(os.path.join(self.bin, "findmnt"), 0o755)
        self.cfg = os.path.join(self.tools, "standin.json")
        self.dev = _block_device()
        with open(self.cfg, "w") as f:
            json.dump({"mounted": (self.dev or "/dev/nfua-none") + "[/@]"}, f)

    tearDown = EfiFinish.tearDown

    def put(self, rel, text):
        os.makedirs(os.path.dirname(os.path.join(self.root, rel)), exist_ok=True)
        with open(os.path.join(self.root, rel), "w") as f:
            f.write(text)

    def read(self, rel):
        with open(os.path.join(self.root, rel)) as f:
            return f.read()

    def run_step(self, rc=0, hw=None, mounted=None):
        import json
        import subprocess
        if mounted is not None:
            with open(self.cfg, "w") as f:
                json.dump({"mounted": mounted}, f)
        step = os.path.join(LIVE, "usr", "libexec", "nfua-live", "install-step")
        env = {"PATH": self.bin + ":/usr/bin:/bin", "LANG": "C", "NFUA_STANDIN": self.cfg,
               "NFUA_INSTALL_HWSETUP": hw or self.hw, "NFUA_INSTALL_PROC": self.proc,
               "NFUA_HWSETUP_RC": str(rc)}
        r = subprocess.run(["sh", step, "defaults", self.root], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = []
        if os.path.exists(self.cfg + ".hwsetup"):
            with open(self.cfg + ".hwsetup") as f:
                calls = [json.loads(x) for x in f]
        return r, calls, self.read("var/log/nfua-install.log")

    def test_hwsetup_gets_the_target_ram_language_and_time_zone(self):
        r, calls, log = self.run_step()
        self.assertEqual(calls, [["--distro", "--target", self.root, "--ram-bytes", str(4001236 * 1024),
                                  "--locale", "uk_UA.UTF-8", "--timezone", "Europe/Kyiv"]])
        self.assertIn("hardware defaults written", r.stdout)
        self.assertIn("hardware defaults written", log)
        self.assertIn("stand-in nfua-hwsetup: wrote nothing", log)       # its own output is kept
        self.assertNotIn("WARNING", log)

    def test_values_that_look_wrong_are_left_out(self):
        os.remove(os.path.join(self.root, "etc/localtime"))
        self.put("etc/timezone", "../../etc/shadow\n")
        self.put("etc/default/locale", "LANG=$(reboot)\n")
        with open(os.path.join(self.proc, "meminfo"), "w") as f:
            f.write("MemTotal: lots\n")
        _r, calls, _log = self.run_step()
        self.assertEqual(calls, [["--distro", "--target", self.root]])
        self.put("etc/timezone", "America/New_York\n")              # Calamares' other way
        os.remove(self.cfg + ".hwsetup")
        _r, calls, _log = self.run_step()
        self.assertEqual(calls[0][-2:], ["--timezone", "America/New_York"])

    def test_a_hwsetup_failure_is_warned_never_fatal(self):
        r, calls, log = self.run_step(rc=3)
        self.assertEqual(len(calls), 1)
        self.assertIn("hardware defaults NOT written: nfua-hwsetup exit 3", r.stderr)
        self.assertIn("WARNING: hardware defaults NOT written", log)
        r, calls, log = self.run_step(hw=os.path.join(self.tools, "missing"))
        self.assertIn("install.py is missing", r.stderr)

    def test_installed_initramfs_keeps_modules_most(self):
        import subprocess
        r, _calls, log = self.run_step()
        conf = os.path.join(self.root, "etc/initramfs-tools/conf.d/nfua-modules.conf")
        self.assertFalse(os.path.exists(conf))
        self.assertIn("MODULES=most kept", log)
        self.assertEqual(self.read("etc/initramfs-tools/initramfs.conf"), "MODULES=most\nBUSYBOX=auto\n")
        # remove stale drop-in on a retry
        self.put("etc/initramfs-tools/conf.d/nfua-modules.conf", "MODULES=dep\n")
        r, _calls, log = self.run_step(mounted="/dev/nfua-none")
        self.assertFalse(os.path.exists(conf))
        self.assertIn("MODULES=most kept", log)

    def test_mitigations_off_leaves_the_kernel_line(self):
        cases = {
            'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash mitigations=off"': 'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"',
            'GRUB_CMDLINE_LINUX="mitigations=off"': 'GRUB_CMDLINE_LINUX=""',
            "GRUB_CMDLINE_LINUX_DEFAULT='mitigations=off quiet mitigations=off splash'":
                "GRUB_CMDLINE_LINUX_DEFAULT='quiet splash'",
            'GRUB_CMDLINE_LINUX="$GRUB_CMDLINE_LINUX mitigations=off nosmt"': 'GRUB_CMDLINE_LINUX="$GRUB_CMDLINE_LINUX nosmt"',
            'export GRUB_CMDLINE_LINUX_DEFAULT="a mitigations=off  b"': 'export GRUB_CMDLINE_LINUX_DEFAULT="a b"',
            'GRUB_CMDLINE_LINUX=mitigations=off': 'GRUB_CMDLINE_LINUX=',
        }
        keep = ['GRUB_CMDLINE_LINUX_DEFAULT="quiet mitigations=auto,nosmt"',     # a stronger choice
                'GRUB_CMDLINE_LINUX="nomitigations=off mitigations=offline"',     # other words
                '# GRUB_CMDLINE_LINUX="mitigations=off" (a comment)',
                'GRUB_TIMEOUT=5']
        for i, (before, after) in enumerate(cases.items()):
            with self.subTest(before=before):
                self.put("etc/default/grub.d/6%d-x.cfg" % i, "GRUB_TIMEOUT=5\n" + before + "\n")
        self.put("etc/default/grub", "\n".join(keep) + "\n")
        r, _calls, log = self.run_step()
        for i, (before, after) in enumerate(cases.items()):
            self.assertEqual(self.read("etc/default/grub.d/6%d-x.cfg" % i), "GRUB_TIMEOUT=5\n" + after + "\n", before)
        self.assertEqual(self.read("etc/default/grub"), "\n".join(keep) + "\n")
        self.assertEqual(log.count("mitigations=off removed"), len(cases))
        self.assertNotIn("WARNING", log)

    def test_runs_after_removelive_before_initramfs_and_grub(self):
        st = _yaml(os.path.join(CAL, "settings.conf"))
        execs = [m for phase in st["sequence"] for k, mods in phase.items() if k == "exec" for m in mods]
        i = execs.index("shellprocess@nfua-defaults")
        # the NVIDIA driver decision sits between them (nfua-hwsetup then sees only units that stay)
        self.assertEqual(execs[i - 2:i], ["shellprocess@nfua-removelive", "shellprocess@nfua-gpudriver"])
        for later in ("initramfs", "grubcfg", "bootloader", "shellprocess@nfua-finish"):
            self.assertLess(i, execs.index(later), later)
        for earlier in ("unpackfs", "locale", "localecfg", "shellprocess@nfua-bootpkg"):
            self.assertGreater(i, execs.index(earlier), earlier)
        conf = _yaml(os.path.join(CAL, "modules", "shellprocess-nfua-defaults.conf"))
        self.assertTrue(conf["dontChroot"])          # nfua-hwsetup runs from the live system

    def test_keyboard_config_strips_empty_variant(self):
        cfg = (
            'Section "InputClass"\n'
            '        Identifier "system-keyboard"\n'
            '        MatchIsKeyboard "on"\n'
            '        Option "XkbLayout" "us"\n'
            '        Option "XkbVariant" ""\n'
            'EndSection\n'
        )
        self.put("etc/X11/xorg.conf.d/00-keyboard.conf", cfg)
        self.run_step()
        got = self.read("etc/X11/xorg.conf.d/00-keyboard.conf")
        self.assertNotIn('XkbVariant', got)
        self.assertIn('Option "XkbLayout" "us"', got)
        self.put("etc/X11/xorg.conf.d/00-keyboard.conf", cfg.replace('""', '"winkeys"'))
        self.run_step()
        self.assertIn('Option "XkbVariant" "winkeys"', self.read("etc/X11/xorg.conf.d/00-keyboard.conf"))



# Stand-in chroot for the package steps (tests only): `chroot ROOT env VAR=.. apt-get purge -y
# --no-download PKG..` acts like dpkg's purge without maintainer scripts: the package leaves the
# fake status file, the files its info/<pkg>.list names leave the fake root. `apt-get -s ... purge`
# (build hook 77) prints "Purg" lines: the named packages plus NFUA_CHROOT_EXTRA. Every call is
# logged; NFUA_CHROOT_RC makes the purge fail before it changes anything.
CHROOT_STANDIN = r"""#!/usr/bin/python3 -I
import json, os, sys
root, a = sys.argv[1], sys.argv[2:]
with open(os.environ["NFUA_STANDIN"] + ".chroot", "a") as f:
    f.write(json.dumps([root] + a) + "\n")
while a and (a[0] == "env" or "=" in a[0]):
    a = a[1:]
if a[:1] != ["apt-get"] or "purge" not in a:
    sys.exit("chroot stand-in: unexpected %r" % a)
pkgs = [x for x in a[a.index("purge") + 1:] if not x.startswith("-")]
if "-s" in a:
    for p in pkgs + os.environ.get("NFUA_CHROOT_EXTRA", "").split():
        print("Purg %s [1]" % p)
    sys.exit(0)
rc = int(os.environ.get("NFUA_CHROOT_RC", "0"))
if rc:
    print("E: stand-in purge failure")
    sys.exit(rc)
st = os.path.join(root, "var/lib/dpkg/status")
with open(st) as f:
    blocks = [b for b in f.read().split("\n\n") if b.strip()]
keep = [b for b in blocks if not any(l == "Package: " + p for l in b.splitlines() for p in pkgs)]
with open(st, "w") as f:
    f.write("\n\n".join(keep) + "\n\n")
for p in pkgs:
    lst = os.path.join(root, "var/lib/dpkg/info", p + ".list")
    if os.path.exists(lst):
        with open(lst) as f:
            for line in f.read().split():
                fp = root + line
                if os.path.isfile(fp) or os.path.islink(fp):
                    os.unlink(fp)
        os.unlink(lst)
    print("Purging configuration files for %s" % p)
"""


def _status(pkgs):
    return "".join("Package: %s\nStatus: install ok installed\nArchitecture: amd64\nVersion: 1\n\n" % p for p in pkgs)


NV_PKGS = ["nvidia-driver-595-open", "linux-modules-nvidia-595-open-generic", "nvidia-kernel-common-595",
           "libnvidia-gl-595", "nvidia-prime", "nvidia-settings", "xserver-xorg-video-nvidia-595"]
# files the stand-in NVIDIA packages own (merged /usr: the lists name /lib/..., the files are in usr/lib)
NV_FILES = {
    "nvidia-kernel-common-595": ["/etc/modprobe.d/nvidia-graphics-drivers-kms.conf",
                                 "/lib/modprobe.d/nvidia-graphics-drivers.conf",
                                 "/lib/systemd/system/nvidia-suspend.service",
                                 "/lib/systemd/system/nvidia-powerd.service",
                                 "/lib/udev/rules.d/71-nvidia.rules"],
    "nvidia-prime": ["/usr/bin/prime-select", "/usr/share/lightdm/lightdm.conf.d/90-nvidia.conf"],
    "nvidia-settings": ["/usr/bin/nvidia-settings"],
    "xserver-xorg-video-nvidia-595": ["/usr/share/X11/xorg.conf.d/10-nvidia.conf"],
}
# files maintainer scripts made (no package owns them): a purge can leave them
NV_UNOWNED = ["/etc/prime-discrete", "/etc/modprobe.d/nvidia-595_hybrid.conf"]


class GpuDriver(unittest.TestCase):
    """install-step gpudriver (NVIDIA ISO): the driver stays only where the live session drives an
    NVIDIA graphics device; otherwise exactly the build-time list is purged, leftovers move to a
    backup folder and the decision is recorded. Fake target root, stand-in chroot / sysfs / proc."""

    def setUp(self):
        import json
        import shutil
        import tempfile
        self.root = tempfile.mkdtemp(prefix="calamares-root-nfuatest-", dir="/tmp")
        self.tools = tempfile.mkdtemp(prefix="nfua-iso-gpu-", dir=paths.build_dir())
        os.makedirs(os.path.join(self.root, "usr/lib"))
        os.symlink("usr/lib", os.path.join(self.root, "lib"))           # merged /usr
        for d in ("etc/modprobe.d", "etc/systemd/system/multi-user.target.wants", "var/lib/dpkg/info",
                  "usr/bin", "usr/lib/systemd/system", "usr/lib/modprobe.d", "usr/lib/udev/rules.d",
                  "usr/share/lightdm/lightdm.conf.d", "usr/share/X11/xorg.conf.d"):
            os.makedirs(os.path.join(self.root, d), exist_ok=True)
        base = ["base-files", "systemd", "linux-firmware-nvidia-graphics"]
        self.put("var/lib/dpkg/status", _status(base + NV_PKGS))
        for p in base + NV_PKGS:
            self.put("var/lib/dpkg/info/%s.list" % p, "".join(f + "\n" for f in NV_FILES.get(p, [])))
        for files in NV_FILES.values():
            for f in files:
                self.put(f.lstrip("/"), "owned by a package\n")
        for f in NV_UNOWNED:
            self.put(f.lstrip("/"), "on\n")
        # the enable link of a unit (dangling once the unit is gone)
        os.symlink("/lib/systemd/system/nvidia-powerd.service",
                   os.path.join(self.root, "etc/systemd/system/multi-user.target.wants/nvidia-powerd.service"))
        # an NVIDIA-named file another package owns (never touched) and the free driver's firmware
        self.put("usr/lib/udev/rules.d/60-nvidia-free.rules", "systemd's\n")
        self.put("var/lib/dpkg/info/systemd.list", "/lib/udev/rules.d/60-nvidia-free.rules\n")
        self.put("usr/lib/firmware/nvidia/gsp.bin", "nouveau loads it\n")
        self.put("var/lib/dpkg/info/linux-firmware-nvidia-graphics.list", "/lib/firmware/nvidia/gsp.bin\n")
        self.live = os.path.join(self.tools, "live")
        os.makedirs(self.live)
        with open(os.path.join(self.live, "remove-nvidia.list"), "w") as f:
            f.write("\n".join(NV_PKGS + ["libnvidia-cfg1-595"]) + "\n")    # the last one: not installed
        self.bin = os.path.join(self.tools, "bin")
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "chroot"), "w") as f:
            f.write(CHROOT_STANDIN)
        os.chmod(os.path.join(self.bin, "chroot"), 0o755)
        self.path = self.bin + ":/usr/bin:/bin"
        self.assertEqual(shutil.which("chroot", path=self.path), os.path.join(self.bin, "chroot"))  # never the real one
        self.sys = os.path.join(self.tools, "sys")
        self.proc = os.path.join(self.tools, "proc")
        os.makedirs(os.path.join(self.sys, "bus/pci/devices"))
        os.makedirs(self.proc)
        self.cfg = os.path.join(self.tools, "standin")
        with open(self.cfg, "w") as f:
            json.dump({}, f)

    tearDown = EfiFinish.tearDown

    def put(self, rel, text):
        fp = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        with open(fp, "w") as f:
            f.write(text)

    def exists(self, rel):
        return os.path.lexists(os.path.join(self.root, rel))

    def pci(self, addr, vendor, cls, driver=None, modalias=None):
        d = os.path.join(self.sys, "bus/pci/devices", addr)
        os.makedirs(d)
        for n, v in (("vendor", vendor), ("class", cls), ("modalias", modalias)):
            if v is None:
                continue
            with open(os.path.join(d, n), "w") as f:
                f.write(v + "\n")
        if driver:
            os.makedirs(os.path.join(self.sys, "bus/pci/drivers", driver), exist_ok=True)
            os.symlink("../../../bus/pci/drivers/" + driver, os.path.join(d, "driver"))

    def installed(self):
        with open(os.path.join(self.root, "var/lib/dpkg/status")) as f:
            return {l[9:] for l in f.read().splitlines() if l.startswith("Package: ")}

    def cmdline(self, text):
        with open(os.path.join(self.proc, "cmdline"), "w") as f:
            f.write(text + "\n")

    def modaliases(self, field, pkg="nvidia-driver-595-open"):
        """Give the stand-in driver package a Modaliases field in the target's dpkg status."""
        st = os.path.join(self.root, "var/lib/dpkg/status")
        with open(st) as f:
            text = f.read()
        head = "Package: %s\n" % pkg
        self.assertIn(head, text)
        with open(st, "w") as f:
            f.write(text.replace(head, head + "Modaliases: %s\n" % field, 1))

    def run_step(self, step="gpudriver", live=None, rc=0):
        import json
        import subprocess
        env = {"PATH": self.path, "LANG": "C", "NFUA_STANDIN": self.cfg, "NFUA_INSTALL_SYS": self.sys,
               "NFUA_INSTALL_PROC": self.proc, "NFUA_INSTALL_LIVE": live or self.live, "NFUA_CHROOT_RC": str(rc)}
        sh = os.path.join(LIVE, "usr", "libexec", "nfua-live", "install-step")
        r = subprocess.run(["sh", sh, step, self.root], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = []
        if os.path.exists(self.cfg + ".chroot"):
            with open(self.cfg + ".chroot") as f:
                calls = [json.loads(x) for x in f]
        return r, calls

    def text(self, rel):
        fp = os.path.join(self.root, rel)
        if not os.path.exists(fp):
            return ""
        with open(fp) as f:
            return f.read()

    def assert_removed(self, r, calls):
        self.assertEqual(len(calls), 1, calls)
        purge = calls[0][calls[0].index("purge") + 1:]
        self.assertEqual(purge[:2], ["-y", "--no-download"])
        self.assertEqual(sorted(purge[2:]), sorted(NV_PKGS))        # exactly the list, only what is installed
        self.assertEqual(self.installed(), {"base-files", "systemd", "linux-firmware-nvidia-graphics"})
        for files in NV_FILES.values():
            for f in files:
                self.assertFalse(self.exists(f.lstrip("/")), f)
        bak = "var/backups/nfua-install/nvidia-leftovers"
        for f in NV_UNOWNED + ["/etc/systemd/system/multi-user.target.wants/nvidia-powerd.service"]:
            self.assertFalse(self.exists(f.lstrip("/")), f)
            self.assertTrue(self.exists(bak + f), f)                 # moved, not deleted
        # no NVIDIA unit, modprobe, X, udev or PRIME file stays (nfua-hwsetup then writes no NVIDIA drop-in)
        import glob
        for g in ("etc/systemd/system/nvidia*", "etc/systemd/system/*/nvidia*", "usr/lib/systemd/system/nvidia*",
                  "etc/modprobe.d/*nvidia*", "usr/lib/modprobe.d/*nvidia*", "usr/share/X11/xorg.conf.d/*nvidia*",
                  "usr/share/lightdm/lightdm.conf.d/*nvidia*", "etc/prime-discrete", "usr/bin/prime-select"):
            self.assertEqual(glob.glob(os.path.join(self.root, g)), [], g)
        # owned by a package that stays: untouched
        self.assertEqual(self.text("usr/lib/udev/rules.d/60-nvidia-free.rules"), "systemd's\n")
        self.assertTrue(self.exists("usr/lib/firmware/nvidia/gsp.bin"))
        rec = self.text("var/lib/nfua-install/gpu-driver.record").splitlines()
        self.assertEqual(rec[0], "decision remove")
        self.assertEqual(sorted(l[7:] for l in rec if l.startswith("purged ")), sorted(NV_PKGS))
        self.assertIn("moved /etc/prime-discrete", rec)
        log = self.text("var/log/nfua-install.log")
        self.assertIn("removing the NVIDIA driver", log)
        self.assertIn("purged %d NVIDIA package(s)" % len(NV_PKGS), log)
        self.assertNotIn("WARNING", log)
        return rec, log

    def assert_kept(self, calls):
        self.assertEqual(calls, [])
        self.assertEqual(self.installed(), {"base-files", "systemd", "linux-firmware-nvidia-graphics"} | set(NV_PKGS))
        for files in NV_FILES.values():
            for f in files:
                self.assertTrue(self.exists(f.lstrip("/")), f)
        for f in NV_UNOWNED:
            self.assertTrue(self.exists(f.lstrip("/")), f)
        self.assertFalse(self.exists("var/backups/nfua-install/nvidia-leftovers"))
        self.assertEqual(self.text("var/lib/nfua-install/gpu-driver.record").splitlines()[0], "decision keep")

    def test_no_nvidia_device_removes_the_driver(self):
        self.pci("0000:0c:00.0", "0x1002", "0x030000", "amdgpu")     # another vendor's card
        self.pci("0000:0c:00.1", "0x10de", "0x040300", "snd_hda_intel")   # an NVIDIA sound function: not graphics
        r, calls = self.run_step()
        rec, log = self.assert_removed(r, calls)
        self.assertIn("reason no NVIDIA graphics device on this computer", rec)

    def test_nvidia_card_on_the_driver_keeps_it(self):
        self.pci("0000:01:00.0", "0x10de", "0x030000", "nvidia")
        r, calls = self.run_step()
        self.assert_kept(calls)
        self.assertIn("NVIDIA driver kept", self.text("var/log/nfua-install.log"))
        self.assertIn("0000:01:00.0:nvidia", self.text("var/lib/nfua-install/gpu-driver.record"))

    def test_hybrid_3d_controller_on_the_driver_keeps_it(self):
        self.pci("0000:00:02.0", "0x8086", "0x030000", "i915")
        self.pci("0000:01:00.0", "0x10de", "0x030200", "nvidia")      # a laptop's discrete GPU (3D class)
        _r, calls = self.run_step()
        self.assert_kept(calls)

    def test_driver_seen_only_in_proc_keeps_it(self):
        self.pci("0000:01:00.0", "0x10de", "0x030000")
        os.makedirs(os.path.join(self.proc, "driver/nvidia/gpus/0000:01:00.0"))
        _r, calls = self.run_step()
        self.assert_kept(calls)

    def test_nvidia_card_on_the_free_driver_removes_it(self):
        # an older card (the live session's "open-source graphics driver" entry): nouveau stays
        self.modaliases(self.SUPPORTED)
        self.pci("0000:01:00.0", "0x10de", "0x030000", "nouveau", self.OLD_CARD)
        os.makedirs(os.path.join(self.proc, "driver/nvidia/gpus"))   # module loaded, no card bound
        r, calls = self.run_step()
        rec, _log = self.assert_removed(r, calls)
        self.assertTrue([l for l in rec if l.startswith("reason NVIDIA device not on the NVIDIA driver")
                         and "0000:01:00.0:nouveau" in l], rec)

    def test_standard_image_changes_nothing(self):
        empty = os.path.join(self.tools, "standard-live")
        os.makedirs(empty)
        r, calls = self.run_step(live=empty)
        self.assertEqual(calls, [])
        self.assertIn("carries no NVIDIA driver", r.stdout)
        self.assertFalse(self.exists("var/lib/nfua-install"))
        self.assertIn("nvidia-driver-595-open", self.installed())

    def test_plan_writes_nothing(self):
        import subprocess
        before = subprocess.run(["find", self.root, "-printf", "%P %s %l\\n"], capture_output=True, text=True).stdout
        r, calls = self.run_step(step="gpudriver-plan")
        self.assertEqual(calls, [])
        self.assertIn("would remove the NVIDIA driver", r.stdout)
        for p in NV_PKGS:
            self.assertIn(p, r.stdout)
        self.assertNotIn("libnvidia-cfg1-595", r.stdout)               # listed, not installed
        after = subprocess.run(["find", self.root, "-printf", "%P %s %l\\n"], capture_output=True, text=True).stdout
        self.assertEqual(before, after)

    def test_a_failed_purge_is_warned_never_fatal(self):
        r, calls = self.run_step(rc=100)
        self.assertEqual(len(calls), 1)
        self.assertIn("the purge failed (apt exit 100)", r.stderr)
        self.assertIn("nvidia-driver-595-open", self.installed())
        rec = self.text("var/lib/nfua-install/gpu-driver.record")
        self.assertIn("left nvidia-driver-595-open", rec)
        self.assertIn("WARNING: graphics driver: NVIDIA packages still installed", self.text("var/log/nfua-install.log"))
        self.assertTrue(self.exists("usr/lib/systemd/system/nvidia-suspend.service"))

    def test_a_failed_purge_moves_no_leftovers(self):
        # the packages are still there (maybe half removed): their maintainer-script files (the PRIME
        # choice, the modprobe file, the enable link) stay with them; nothing goes to the backup folder
        r, _calls = self.run_step(rc=100)
        for f in NV_UNOWNED + ["/etc/systemd/system/multi-user.target.wants/nvidia-powerd.service"]:
            self.assertTrue(os.path.lexists(os.path.join(self.root, f.lstrip("/"))), f)
        self.assertFalse(self.exists("var/backups/nfua-install/nvidia-leftovers"))
        rec = self.text("var/lib/nfua-install/gpu-driver.record").splitlines()
        self.assertFalse([l for l in rec if l.startswith("moved ")], rec)
        self.assertIn("leftovers kept: the purge failed", rec)
        self.assertIn("NVIDIA leftovers not moved", r.stderr)
        self.assertIn("WARNING: graphics driver: NVIDIA leftovers not moved", self.text("var/log/nfua-install.log"))

    # ---- Safe Graphics: nomodeset on the live kernel line ----
    SUPPORTED = "nvidia(pci:v000010DEd00002684sv*sd*bc03sc*i*, pci:v000010DEd00002782sv*sd*bc03sc*i*, " \
                "pci:v000010DEd000028E0sv*sd*bc03sc*i*)"
    CARD = "pci:v000010DEd00002782sv00001569sd0000F294bc03sc00i00"          # in SUPPORTED
    OLD_CARD = "pci:v000010DEd00001B80sv00001043sd000085AAbc03sc00i00"      # not in it (an older card)
    SAFE = "BOOT_IMAGE=/casper/vmlinuz boot=casper nomodeset quiet splash ---"

    def test_safe_graphics_on_a_supported_card_keeps_the_driver(self):
        self.modaliases(self.SUPPORTED)
        self.cmdline(self.SAFE)
        self.pci("0000:01:00.0", "0x10de", "0x030000", None, self.CARD)        # nomodeset: no driver bound
        self.pci("0000:01:00.1", "0x10de", "0x040300", "snd_hda_intel", "pci:v000010DEd000022BCsv00001569sd0000F294bc04sc03i00")
        r, calls = self.run_step()
        self.assert_kept(calls)
        rec = self.text("var/lib/nfua-install/gpu-driver.record")
        self.assertIn("reason safe-graphics nomodeset, a supported NVIDIA card", rec)
        self.assertIn("0000:01:00.0:no driver", rec)
        self.assertIn("NVIDIA driver kept", r.stdout)
        # the plan says the same and writes nothing
        import shutil
        shutil.rmtree(os.path.join(self.root, "var/lib/nfua-install"))
        r, calls = self.run_step(step="gpudriver-plan")
        self.assertEqual(calls, [])
        self.assertIn("NVIDIA driver kept", r.stdout)
        self.assertFalse(self.exists("var/lib/nfua-install"))

    def test_safe_graphics_hybrid_3d_controller_keeps_the_driver(self):
        self.modaliases(self.SUPPORTED)
        self.cmdline(self.SAFE)
        self.pci("0000:00:02.0", "0x8086", "0x030000", None, "pci:v00008086d0000A7A0sv*")
        self.pci("0000:01:00.0", "0x10de", "0x030200", None, self.CARD.replace("bc03sc00", "bc03sc02"))
        _r, calls = self.run_step()
        self.assert_kept(calls)

    def test_without_safe_graphics_supported_card_with_no_driver_keeps_it(self):
        # P0-5: Secure Boot MOK / transient load failure on a supported Turing+ card must NOT purge nvidia-driver
        self.modaliases(self.SUPPORTED)
        self.cmdline("BOOT_IMAGE=/casper/vmlinuz boot=casper quiet splash ---")
        self.pci("0000:01:00.0", "0x10de", "0x030000", None, self.CARD)
        _r, calls = self.run_step()
        self.assert_kept(calls)
        rec = self.text("var/lib/nfua-install/gpu-driver.record")
        self.assertIn("reason supported NVIDIA card (driver not bound in live session)", rec)
        self.assertNotIn("nomodeset", rec)

    def test_without_safe_graphics_unsupported_card_still_removes_it(self):
        # Unsupported card (e.g. Pascal / Maxwell) with look-alike kernel cmdline words is still purged
        self.modaliases(self.SUPPORTED)
        self.cmdline("boot=casper nomodeset=0 xnomodeset nomodeset2 quiet")
        self.pci("0000:01:00.0", "0x10de", "0x030000", None, self.OLD_CARD)
        r, calls = self.run_step()
        rec, _log = self.assert_removed(r, calls)
        self.assertFalse([l for l in rec if "Safe Graphics" in l], rec)

    def test_safe_graphics_on_an_unsupported_card_removes_it(self):
        self.modaliases(self.SUPPORTED)
        self.cmdline(self.SAFE)
        self.pci("0000:01:00.0", "0x10de", "0x030000", None, self.OLD_CARD)
        r, calls = self.run_step()
        rec, _log = self.assert_removed(r, calls)
        self.assertTrue([l for l in rec if l.startswith("reason ") and "not a card the image's NVIDIA driver supports" in l],
                        rec)

    def test_safe_graphics_unsupported_card_on_another_driver_removes_it(self):
        self.modaliases(self.SUPPORTED)
        self.cmdline(self.SAFE)
        self.pci("0000:01:00.0", "0x10de", "0x030000", "nouveau", self.OLD_CARD)
        r, calls = self.run_step()
        self.assert_removed(r, calls)

    def test_safe_graphics_without_a_supported_list_removes_it_and_warns(self):
        self.cmdline(self.SAFE)                                   # the driver package has no Modaliases
        self.pci("0000:01:00.0", "0x10de", "0x030000", None, self.CARD)
        r, calls = self.run_step(step="gpudriver-plan")
        self.assertIn("would remove the NVIDIA driver", r.stdout)
        self.assertIn("lists no supported PCI ids", r.stderr)
        self.assertEqual(calls, [])
        # a field with shell / glob tricks gives no pattern: nothing matches by accident
        self.modaliases("nvidia(*, pci:v000010DEd0000278?sv*, pci:$(touch /tmp/x)*, [a-z]*)")
        r, calls = self.run_step(step="gpudriver-plan")
        self.assertIn("would remove the NVIDIA driver", r.stdout)

    def test_safe_graphics_card_without_a_modalias_removes_it(self):
        self.modaliases(self.SUPPORTED)
        self.cmdline(self.SAFE)
        self.pci("0000:01:00.0", "0x10de", "0x030000")
        r, calls = self.run_step()
        self.assert_removed(r, calls)

    def test_safe_graphics_without_an_nvidia_card_removes_it(self):
        self.modaliases(self.SUPPORTED)
        self.cmdline(self.SAFE)
        self.pci("0000:0c:00.0", "0x1002", "0x030000", None, "pci:v00001002d0000744Csv*")
        r, calls = self.run_step()
        rec, _log = self.assert_removed(r, calls)
        self.assertIn("reason no NVIDIA graphics device on this computer", rec)

    def test_this_pc_s_card_under_safe_graphics(self):
        # read only: this computer's NVIDIA card (its sysfs modalias) against the Modaliases field of the
        # driver package installed here, copied into the stand-in target
        import glob
        field = ""
        try:
            with open("/var/lib/dpkg/status") as f:
                for block in f.read().split("\n\n"):
                    lines = block.splitlines()
                    if "Package: nvidia-driver-595-open" in lines and "Status: install ok installed" in lines:
                        field = next((l[12:] for l in lines if l.startswith("Modaliases: ")), "")
        except OSError:
            pass
        cards = []
        for d in glob.glob("/sys/bus/pci/devices/*"):
            try:
                with open(d + "/vendor") as f, open(d + "/class") as g, open(d + "/modalias") as h:
                    if f.read().strip() == "0x10de" and g.read().strip()[:6] in ("0x0300", "0x0302"):
                        cards.append(h.read().strip())
            except OSError:
                continue
        if not field or not cards:
            self.skipTest("no NVIDIA card or no installed nvidia-driver-595-open on this computer")
        self.modaliases(field)
        self.cmdline(self.SAFE)
        self.pci("0000:01:00.0", "0x10de", "0x030000", None, cards[0])
        _r, calls = self.run_step()
        self.assert_kept(calls)

    def test_unreadable_pci_keeps_the_driver(self):
        import shutil
        shutil.rmtree(os.path.join(self.sys, "bus"))
        r, calls = self.run_step()
        self.assertEqual(calls, [])
        self.assertIn("PCI devices could not be read", r.stderr)
        self.assertIn("nvidia-driver-595-open", self.installed())

    def test_live_unit_conditions_leave_with_the_live_files(self):
        # removelive deletes hook 77's live-only drop-ins, so nfua-hwsetup (defaults) decides alone
        drop = "/etc/systemd/system/nvidia-suspend.service.d/59-nfua-live-needs-driver.conf"
        self.put(drop.lstrip("/"), "[Unit]\nConditionPathExists=/proc/driver/nvidia/gpus\n")
        with open(os.path.join(self.live, "remove-packages.list"), "w") as f:
            f.write("casper\n")
        with open(os.path.join(self.live, "remove-files.list"), "w") as f:
            f.write(drop + "\n")
        self.pci("0000:01:00.0", "0x10de", "0x030000", "nvidia")
        self.run_step(step="removelive")
        self.assertFalse(self.exists(drop.lstrip("/")))
        _r, calls = self.run_step()
        self.assertEqual(len(calls), 1)                                # only removelive's purge
        self.assertTrue(self.exists("usr/lib/systemd/system/nvidia-suspend.service"))

    def test_hwsetup_writes_unit_conditions_only_where_the_driver_stays(self):
        # the pinned nfua-hwsetup's distro plan (dry run) on the target after this step
        import json
        import subprocess
        try:
            rs = {r["name"]: r for r in sources.repos()}
            hw = sources.export(rs["nfua-hwsetup"])
            lib = sources.export(rs["nfua-common"])
        except runner.BuildError as e:
            self.skipTest("pinned repos not available here: %s" % e)
        def plan():
            env = {"PATH": "/usr/bin:/bin", "LANG": "C", "PYTHONPATH": lib, "HOME": self.tools}
            p = subprocess.run([sys.executable, "-B", os.path.join(hw, "install.py"), "--distro", "--target",
                                self.root, "--ram-bytes", str(8 << 30), "--dry-run", "--json"],
                               env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            return {x["id"]: x for x in json.loads(p.stdout)["parts"]}["nvidia"]
        self.assertTrue(plan()["install"])                             # the NVIDIA image as unpacked
        self.run_step()                                                # no NVIDIA device: removed
        self.assertFalse(plan()["install"], plan())

    def test_freegpu_on_free_driver_removes_it_and_logs(self):
        self.cmdline("BOOT_IMAGE=/casper/vmlinuz boot=casper modprobe.blacklist=nvidia,nvidia_drm,"
                     "nvidia_modeset,nvidia_uvm nouveau.modeset=1 nfua.freegpu quiet splash ---")
        self.pci("0000:01:00.0", "0x10de", "0x030000", "nouveau")
        r, calls = self.run_step()
        rec, log = self.assert_removed(r, calls)
        self.assertIn("open-source graphics driver (nfua.freegpu)", r.stdout)
        self.assertIn("open-source graphics driver (nfua.freegpu)", log)
        self.assertTrue([l for l in rec if l.startswith("reason ") and "open-source graphics driver (nfua.freegpu)" in l],
                        rec)

    def test_freegpu_overrides_safe_graphics_unbound_card_keep(self):
        self.modaliases(self.SUPPORTED)
        self.cmdline("BOOT_IMAGE=/casper/vmlinuz boot=casper nomodeset nfua.freegpu quiet splash ---")
        self.pci("0000:01:00.0", "0x10de", "0x030000", None, self.CARD)
        r_plan, calls_plan = self.run_step(step="gpudriver-plan")
        self.assertEqual(calls_plan, [])
        self.assertIn("open-source graphics driver (nfua.freegpu)", r_plan.stdout)
        self.assertIn("would remove the NVIDIA driver", r_plan.stdout)
        self.assertFalse(self.exists("var/lib/nfua-install"))
        r, calls = self.run_step()
        rec, log = self.assert_removed(r, calls)
        self.assertIn("open-source graphics driver (nfua.freegpu)", r.stdout)
        self.assertIn("open-source graphics driver (nfua.freegpu)", log)
        self.assertTrue([l for l in rec if l.startswith("reason ") and "open-source graphics driver (nfua.freegpu)" in l],
                        rec)

    def test_freegpu_word_boundary_is_strict(self):
        self.modaliases(self.SUPPORTED)
        self.cmdline("boot=casper nomodeset nfua.freegpu=0 xnfua.freegpu nfua.freegpu2 quiet")
        self.pci("0000:01:00.0", "0x10de", "0x030000", None, self.CARD)
        _r, calls = self.run_step()
        self.assert_kept(calls)

    def test_freegpu_failed_purge_skips_leftovers(self):
        self.cmdline("boot=casper nfua.freegpu quiet splash ---")
        self.pci("0000:01:00.0", "0x10de", "0x030000", "nouveau")
        r, calls = self.run_step(rc=100)
        self.assertEqual(len(calls), 1)
        for f in NV_UNOWNED + ["/etc/systemd/system/multi-user.target.wants/nvidia-powerd.service"]:
            self.assertTrue(os.path.lexists(os.path.join(self.root, f.lstrip("/"))), f)
        self.assertFalse(self.exists("var/backups/nfua-install/nvidia-leftovers"))
        rec = self.text("var/lib/nfua-install/gpu-driver.record").splitlines()
        self.assertIn("leftovers kept: the purge failed", rec)
        self.assertIn("NVIDIA leftovers not moved", r.stderr)

    def test_casper_bottom_19nfua_freegpu_script(self):
        import shutil
        import subprocess
        import tempfile
        script = os.path.join(LIVE, "usr", "share", "initramfs-tools", "scripts", "casper-bottom", "19nfua_freegpu")
        self.assertTrue(os.path.isfile(script))
        self.assertTrue(os.access(script, os.X_OK), script)
        out = paths.folder("debs-freegpu")
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as src:
            shutil.copytree(LIVE, os.path.join(src, "nfua-live"), symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
            deb = debs.build("nfua-live", out, src_root=src)
        self.assertEqual(debs.lint(deb), [])
        hooks = sorted(f for f in os.listdir(os.path.join(paths.CONFIG, "hooks")) if f.endswith(".sh"))
        self.assertLess(hooks.index("15-nfua-debs.sh"), hooks.index("50-live.sh"))
        with open(os.path.join(paths.CONFIG, "hooks", "50-live.sh")) as f:
            live50 = f.read()
        self.assertIn("update-initramfs -u -k", live50)
        self.assertIn("update-initramfs -c -k", live50)
        r_pre = subprocess.run(["sh", script, "prereqs"], capture_output=True, text=True)
        self.assertEqual(r_pre.returncode, 0, r_pre.stderr)
        self.assertEqual(r_pre.stdout.strip(), "")
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            proc = os.path.join(d, "proc")
            root = os.path.join(d, "root")
            os.makedirs(proc)
            os.makedirs(os.path.join(root, "usr/lib/modprobe.d"))
            os.symlink("usr/lib", os.path.join(root, "lib"))
            os.makedirs(os.path.join(root, "etc/modprobe.d"))
            lib_conf = os.path.join(root, "usr/lib/modprobe.d/nvidia-graphics-drivers.conf")
            etc_conf = os.path.join(root, "etc/modprobe.d/nvidia-custom.conf")
            kms_conf = os.path.join(root, "etc/modprobe.d/nvidia-graphics-drivers-kms.conf")
            _write(lib_conf, "blacklist nouveau\nblacklist lbm-nouveau\nblacklist nova\nblacklist nova_core\n"
                             "alias nouveau off\nalias lbm-nouveau off\nalias nova off\nalias nova_core off\n")
            _write(etc_conf, "blacklist nouveau\nblacklist nova\n")
            _write(kms_conf, "options nvidia_drm modeset=1\n")
            _write(os.path.join(proc, "cmdline"), "boot=casper quiet splash ---\n")
            env = {"PATH": "/usr/bin:/bin", "NFUA_FREEGPU_PROC": proc, "NFUA_FREEGPU_ROOT": root}
            r_no = subprocess.run(["sh", script], env=env, capture_output=True, text=True)
            self.assertEqual(r_no.returncode, 0, r_no.stderr)
            self.assertFalse(os.path.exists(os.path.join(root, "etc/modprobe.d/99-nfua-freegpu.conf")))
            with open(etc_conf) as f:
                self.assertEqual(f.read(), "blacklist nouveau\nblacklist nova\n")
            _write(os.path.join(proc, "cmdline"), "boot=casper nfua.freegpu quiet splash ---\n")
            r_yes = subprocess.run(["sh", script], env=env, capture_output=True, text=True)
            self.assertEqual(r_yes.returncode, 0, r_yes.stderr)
            with open(os.path.join(root, "etc/modprobe.d/99-nfua-freegpu.conf")) as f:
                self.assertEqual(f.read(), "blacklist nvidia\nblacklist nvidia_drm\nblacklist nvidia_modeset\nblacklist nvidia_uvm\n")
            with open(lib_conf) as f:
                lib_lines = f.read().splitlines()
            self.assertTrue(all(l.startswith("# nfua.freegpu: ") for l in lib_lines), lib_lines)
            with open(etc_conf) as f:
                etc_lines = f.read().splitlines()
            self.assertTrue(all(l.startswith("# nfua.freegpu: ") for l in etc_lines), etc_lines)
            with open(kms_conf) as f:
                self.assertEqual(f.read(), "options nvidia_drm modeset=1\n")


class NvidiaLists(unittest.TestCase):
    """Build hook 77 (after hook 75): the NVIDIA image's removal list and the live session's unit
    conditions; nothing for an image without NVIDIA driver packages. Fake image, stand-in chroot."""

    HOOK = os.path.join(paths.CONFIG, "hooks", "77-nvidia-lists.sh")

    def setUp(self):
        import json
        import shutil
        import tempfile
        os.makedirs(paths.sub("tmp"), exist_ok=True)
        self.root = tempfile.mkdtemp(prefix="mmdebstrap.nfuatest-", dir=paths.sub("tmp"))
        self.tools = tempfile.mkdtemp(prefix="nfua-iso-hook77-", dir=paths.build_dir())
        self.share = os.path.join(self.root, "usr/share/nfua-live")
        for d in ("etc", "var/lib/dpkg", "usr/lib/systemd/system"):
            os.makedirs(os.path.join(self.root, d))
        os.makedirs(self.share)
        self.live_rm = ["casper", "calamares", "calamares-data", "libyaml-cpp0.8", "nfua-live", "nfua-calamares-settings"]
        with open(os.path.join(self.share, "remove-packages.list"), "w") as f:
            f.write("\n".join(sorted(self.live_rm)) + "\n")
        with open(os.path.join(self.share, "remove-files.list"), "w") as f:
            f.write("/etc/calamares\n/usr/share/nfua-live\n")
        self.bin = os.path.join(self.tools, "bin")
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "chroot"), "w") as f:
            f.write(CHROOT_STANDIN)
        os.chmod(os.path.join(self.bin, "chroot"), 0o755)
        self.path = self.bin + ":/usr/bin:/bin"
        self.assertEqual(shutil.which("chroot", path=self.path), os.path.join(self.bin, "chroot"))
        self.cfg = os.path.join(self.tools, "standin")
        with open(self.cfg, "w") as f:
            json.dump({}, f)

    def tearDown(self):
        import shutil
        for d in (self.root, self.tools):
            if d.startswith(paths.build_dir() + os.sep):
                shutil.rmtree(d, ignore_errors=True)

    def image(self, pkgs, units=()):
        with open(os.path.join(self.root, "var/lib/dpkg/status"), "w") as f:
            f.write(_status(pkgs))
        for u in units:
            with open(os.path.join(self.root, "usr/lib/systemd/system", u), "w") as f:
                f.write("[Unit]\nDescription=stand-in\n")

    def run_hook(self, extra="", ok=True):
        import subprocess
        env = {"PATH": self.path, "LANG": "C", "NFUA_STANDIN": self.cfg, "NFUA_CHROOT_EXTRA": extra,
               "NFUA_ISO_CONFIG": paths.CONFIG, "NFUA_ISO_BUILD": paths.build_dir()}
        r = subprocess.run(["sh", self.HOOK, self.root], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        return r

    def removal(self):
        p = os.path.join(self.share, "remove-nvidia.list")
        if not os.path.exists(p):
            return None
        with open(p) as f:
            return f.read().split()

    def test_nvidia_image_gets_the_exact_list_and_live_conditions(self):
        nv = config.package_list("nvidia") + ["nvidia-kernel-common-595", "libnvidia-gl-595"]
        self.image(["base-files", "linux-firmware-nvidia-graphics", "casper"] + nv,
                   units=("nvidia-suspend.service", "nvidia-persistenced.service"))
        # what only the NVIDIA packages needed leaves too; what the live-only packages take is theirs
        r = self.run_hook(extra="screen-resolution-extra libyaml-cpp0.8")
        self.assertEqual(sorted(self.removal()), sorted(set(nv + ["screen-resolution-extra"])))
        self.assertIn("packages leave on computers without an NVIDIA driver in use", r.stdout)
        # the simulation: live-only and NVIDIA packages together, never a real purge
        import json
        with open(self.cfg + ".chroot") as f:
            calls = [json.loads(x) for x in f]
        self.assertEqual(len(calls), 1)
        self.assertIn("-s", calls[0])
        for p in ("casper", "calamares", "nvidia-driver-595-open"):
            self.assertIn(p, calls[0])
        with open(os.path.join(self.share, "remove-files.list")) as f:
            rm = f.read().splitlines()
        for u in ("nvidia-suspend.service", "nvidia-persistenced.service"):
            rel = "etc/systemd/system/%s.d/59-nfua-live-needs-driver.conf" % u
            with open(os.path.join(self.root, rel), "rb") as f:
                data = f.read()
            self.assertRegex(data, gate.NVIDIA_CONDITION)             # gate B's own rule
            self.assertNotRegex(data, gate.CONDITION_RESET)
            self.assertIn("/" + rel, rm)                              # the installer removes it

    def test_image_without_nvidia_gets_nothing(self):
        self.image(["base-files", "linux-firmware-nvidia-graphics", "casper"])
        with open(os.path.join(self.share, "remove-nvidia.list"), "w") as f:
            f.write("stale\n")                                         # from an earlier hook run
        r = self.run_hook()
        self.assertIsNone(self.removal())
        self.assertIn("no NVIDIA driver in this image", r.stdout)
        self.assertFalse(os.path.exists(self.cfg + ".chroot"))
        self.assertFalse(os.path.exists(os.path.join(self.root, "etc/systemd/system")))
        with open(os.path.join(self.share, "remove-files.list")) as f:
            self.assertEqual(f.read(), "/etc/calamares\n/usr/share/nfua-live\n")

    def test_a_system_package_on_the_list_fails_the_build(self):
        self.image(["base-files"] + config.package_list("nvidia"))
        sysp = config.package_list("desktop")[0]
        r = self.run_hook(extra=sysp, ok=False)
        self.assertIn("would remove system package " + sysp, r.stderr)

    def test_an_nvidia_package_the_simulation_keeps_fails_the_build(self):
        self.image(["base-files"] + config.package_list("nvidia"))
        # a live-only package that is also an NVIDIA one would be dropped from the list by the
        # subtraction: the build stops instead of shipping an incomplete list
        with open(os.path.join(self.share, "remove-packages.list"), "a") as f:
            f.write(config.package_list("nvidia")[0] + "\n")
        r = self.run_hook(ok=False)
        self.assertIn("missing from the NVIDIA removal list", r.stderr)

    def test_one_nvidia_name_rule(self):
        # the gate, the build hook and the installer step use the same package rule
        import re
        for f in (self.HOOK, os.path.join(LIVE, "usr", "libexec", "nfua-live", "install-step")):
            with open(f) as fh:
                m = re.search(r"""(?:rx|nvidia_rx)='([^']+)'""", fh.read())
            self.assertTrue(m, f)
            self.assertEqual(m.group(1), "^(nvidia-|libnvidia-|linux-modules-nvidia-|linux-objects-nvidia-"
                                         "|linux-signatures-nvidia-|xserver-xorg-video-nvidia|nfua-os-nvidia$)", f)
            self.assertEqual(m.group(1)[2:-1].split("|"),
                             gate.NVIDIA_PACKAGE.pattern[4:-1].split("|"), f)
        self.assertTrue(gate.NVIDIA_PACKAGE.match("nfua-os-nvidia"))
        self.assertFalse(gate.NVIDIA_PACKAGE.match("nfua-os-nvidia-extra"))
        self.assertFalse(gate.NVIDIA_PACKAGE.match("nfua-os-desktop"))

    def test_only_the_nvidia_variant_ships_the_driver_and_its_removal_set(self):
        # rendered variant configs: the standard image has no NVIDIA driver part (so no list and
        # no gpudriver work); the NVIDIA image's driver packages are all ones the list covers
        s, n = config.variant("standard"), config.variant("nvidia")
        self.assertEqual([p for p in config.packages(s) if gate.NVIDIA_PACKAGE.match(p)], [])
        nv = [p for p in config.packages(n) if gate.NVIDIA_PACKAGE.match(p)]
        self.assertEqual(sorted(nv), sorted(config.package_list("nvidia")))
        self.assertTrue(nv)


class Sources(unittest.TestCase):
    """The NFUA repos in the image: a pinned commit's files only (git archive), the parts and
    exclusions of config/repos.toml, the installer's needs checked, hook 30 copies them."""

    def test_repos_toml(self):
        rs = {r["name"]: r for r in sources.repos()}
        self.assertEqual(rs["nfua-hwsetup"]["needs"], {"install.py": "--distro",
                                                       "nfua_hwsetup/plan.py": "60-nfua-distributor.cfg"})
        # final M3 integration: every repo stages with its own K1 installer, the library with
        # install-library.py (library rule H-31); no pipeline-side K2 overlay is left
        self.assertEqual([n for n, r in rs.items() if r["stage"] == "copy"], [])
        self.assertFalse(os.path.exists(os.path.join(paths.CONFIG, "packaging")))
        self.assertEqual(rs["nfua-common"]["installer"], "install-library.py")
        self.assertEqual({r["installer"] for n, r in rs.items() if n != "nfua-common"}, {"install.py"})
        self.assertNotIn("nfua-commander", rs)
        self.assertEqual([n for n, r in rs.items() if r["session"]], ["nfua-session"])
        self.assertEqual((rs["nfua-frames"]["package"], rs["snip"]["package"], rs["nfua-shell"]["package"],
                          rs["linux-gamecapture"]["package"]),
                         ("nfua-theme", "nfua-snip", "nfua-shell", "linux-gamecapture"))  # never nfua-shell-dev
        meta = set(config.package_list("nfua-os-desktop", folder="meta"))
        shipped_meta = meta | set(config.package_list("nfua-os-desktop-recommends", folder="meta"))
        for r in rs.values():
            self.assertRegex(r["commit"], r"^[0-9a-f]{40}$")
            self.assertIn(r["package"], shipped_meta)                       # every pinned package ships
        for added in ("nfua-polkit-agent", "nfua-terminal", "nfua-syscheck",
                      "nfua-scroll", "nfua-overlay", "nfua-window-memory", "nfua-phonelink",
                      "nfua-voice", "nfua-dictate", "linux-gamecapture"):
            self.assertIn(added, rs)
            self.assertIn(added, shipped_meta)
        self.assertIn("seahorse", meta)
        self.assertEqual(len(rs), 77)

    def test_library_export_leaves_out_the_old_names_table(self):
        # wave B0 I3: the pre-rebrand name table never reaches the image, and the exported library
        # runs without it (legacy.table_files() skips a missing file: no old names, new folders)
        import json
        import subprocess
        import tempfile
        r = {x["name"]: x for x in sources.repos()}["nfua-common"]
        self.assertIn("nfua_common/data/legacy-names.txt", r["exclude"])
        try:
            lib = sources.export(r)
        except runner.BuildError as e:
            self.skipTest("pinned library not available here: %s" % e)
        got = [os.path.relpath(os.path.join(d, n), lib) for d, _x, fs in os.walk(lib) for n in fs]
        self.assertEqual([g for g in got if g.endswith("legacy-names.txt")], [])
        self.assertIn("nfua_common/data/brand-banned.txt", got)          # brand.load() needs it
        self.assertIn("nfua_common/legacy.py", got)
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as home:
            code = ("import json, os, sys; sys.path.insert(0, sys.argv[1]); "
                    "import nfua_common; from nfua_common import legacy, installer, gpu, brand; "
                    "env = {'HOME': sys.argv[2], 'XDG_CONFIG_HOME': os.path.join(sys.argv[2], '.config')}; "
                    "print(json.dumps({'file': legacy.__file__, 'tables': legacy.table_files(), "
                    "'active': legacy.active(), 'old': legacy.old('config', 'nfua/shell'), "
                    "'dir': legacy.xdg_dir('config', 'nfua/shell', env), 'rules': brand.load() is not None}))")
            p = subprocess.run([sys.executable, "-I", "-B", "-c", code, lib, home], capture_output=True, text=True,
                               env={"PATH": "/usr/bin:/bin", "LANG": "C"})
            self.assertEqual(p.returncode, 0, p.stderr)
            out = json.loads(p.stdout)
            self.assertTrue(out["file"].startswith(lib + os.sep), out["file"])      # the exported copy
            self.assertEqual(out["tables"], [])
            self.assertFalse(out["active"])
            self.assertEqual(out["old"], [])
            self.assertEqual(out["dir"], os.path.join(home, ".config", "nfua", "shell"))
            self.assertTrue(out["rules"])
            self.assertEqual(os.listdir(home), [])                                  # creates nothing

    def _git(self, repo, *args):
        import subprocess
        env = {"PATH": "/usr/bin:/bin", "HOME": repo, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
               "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
               "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid"}
        return subprocess.run(["git", "-C", repo] + list(args), env=env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def test_export_takes_the_commit_only(self):
        import tempfile
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as apps:
            repo = os.path.join(apps, "nfua-demo")
            os.makedirs(os.path.join(repo, "tests"))
            os.makedirs(os.path.join(repo, "lib"))
            for rel, text in (("install.py", "MODES = ['--distro']\n"), ("tests/t.py", "x\n"),
                              ("lib/a.py", "a\n"), ("lib/private.txt", "p\n")):
                with open(os.path.join(repo, rel), "w") as f:
                    f.write(text)
            self._git(repo, "init", "-q")
            self._git(repo, "add", ".")
            self._git(repo, "commit", "-q", "-m", "one")
            commit = self._git(repo, "rev-parse", "HEAD")
            with open(os.path.join(repo, "lib", "a.py"), "w") as f:
                f.write("changed after the commit\n")
            with open(os.path.join(repo, "untracked.txt"), "w") as f:
                f.write("u\n")
            old = os.environ.get("NFUA_ISO_APPS")
            os.environ["NFUA_ISO_APPS"] = apps
            try:
                r = {"name": "nfua-demo", "commit": commit, "dest": "usr/lib/nfua/nfua-demo", "parts": [],
                     "exclude": ["tests", "lib/private.txt"], "needs": {"install.py": "--distro"}}
                out = sources.export(r)
                got = sorted(os.path.relpath(os.path.join(d, n), out) for d, _x, fs in os.walk(out) for n in fs)
                self.assertEqual(got, ["install.py", "lib/a.py"])
                with open(os.path.join(out, "lib", "a.py")) as f:
                    self.assertEqual(f.read(), "a\n")               # the commit, not the working folder
                out = sources.export(dict(r, parts=["lib"], exclude=[], needs={}))
                got = sorted(os.path.relpath(os.path.join(d, n), out) for d, _x, fs in os.walk(out) for n in fs)
                self.assertEqual(got, ["lib/a.py", "lib/private.txt"])
                with self.assertRaises(runner.BuildError) as e:     # a pin without the installer's mode
                    sources.export(dict(r, needs={"install.py": "--target-root"}))
                self.assertIn("pin a commit that has it", str(e.exception))
                with self.assertRaises(runner.BuildError):
                    sources.export(dict(r, commit="0" * 40))
            finally:
                if old is None:
                    del os.environ["NFUA_ISO_APPS"]
                else:
                    os.environ["NFUA_ISO_APPS"] = old

    def test_bad_entries_are_refused(self):
        import tomllib
        good = {"name": "nfua-x", "package": "nfua-x", "commit": "a" * 40, "stage": "copy", "dest": "usr/lib/nfua/nfua-x"}
        for bad in ({"name": "Bad_Name"}, {"commit": "abc1234"}, {"dest": "etc/x"}, {"dest": "usr/lib/../../etc"},
                    {"exclude": ["../x"]}, {"parts": ["/abs"]}, {"package": "other-name"}, {"stage": "rsync"},
                    {"stage": "install"}, {"subdir": "../x"}, {"surprise": "x"}, {"session": "yes"}):
            path = os.path.join(paths.CONFIG, "repos.toml")
            entry = dict(good, **bad)
            text = "[[repo]]\n" + "".join("%s = %s\n" % (k, _toml(v)) for k, v in entry.items())
            tomllib.loads(text)
            import unittest.mock
            with unittest.mock.patch("builtins.open", unittest.mock.mock_open(read_data=text.encode())):
                with self.assertRaises(config.ConfigError, msg=str(bad)):
                    sources.repos()
            self.assertTrue(os.path.isfile(path))

    def test_good_entry_is_taken(self):
        import unittest.mock
        good = {"name": "nfua-x", "package": "nfua-x", "commit": "a" * 40, "stage": "copy", "dest": "usr/lib/nfua/nfua-x"}
        text = "[[repo]]\n" + "".join("%s = %s\n" % (k, _toml(v)) for k, v in good.items())
        with unittest.mock.patch("builtins.open", unittest.mock.mock_open(read_data=text.encode())):
            r = sources.repos()[0]
        self.assertEqual((r["package"], r["stage"], r["session"], r["subdir"]), ("nfua-x", "copy", False, ""))
        text2 = text.replace('stage = "copy"\n', "").replace('dest = "usr/lib/nfua/nfua-x"\n', "")
        with unittest.mock.patch("builtins.open", unittest.mock.mock_open(read_data=text2.encode())):
            self.assertEqual(sources.repos()[0]["stage"], "install")          # K1 is the default

    def test_parts_export_keeps_the_root_licence(self):
        # gate A reads the root LICENSE even when only some parts of a repo ship
        import tempfile
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as apps:
            repo = os.path.join(apps, "nfua-demo")
            os.makedirs(os.path.join(repo, "lib"))
            for rel, text in (("LICENSE", "lic\n"), ("lib/a.py", "a\n"), ("other.txt", "o\n")):
                with open(os.path.join(repo, rel), "w") as f:
                    f.write(text)
            self._git(repo, "init", "-q")
            self._git(repo, "add", ".")
            self._git(repo, "commit", "-q", "-m", "one")
            commit = self._git(repo, "rev-parse", "HEAD")
            old = os.environ.get("NFUA_ISO_APPS")
            os.environ["NFUA_ISO_APPS"] = apps
            try:
                out = sources.export({"name": "nfua-demo", "commit": commit, "parts": ["lib"], "exclude": [], "needs": {}})
                got = sorted(os.path.relpath(os.path.join(d, n), out) for d, _x, fs in os.walk(out) for n in fs)
                self.assertEqual(got, ["LICENSE", "lib/a.py"])
            finally:
                if old is None:
                    del os.environ["NFUA_ISO_APPS"]
                else:
                    os.environ["NFUA_ISO_APPS"] = old

    def test_hook_30_is_retired(self):
        self.assertFalse(os.path.exists(os.path.join(paths.CONFIG, "hooks", "30-nfua-repos.sh")))
        with open(os.path.join(REPO, "nfua_iso", "sources.py")) as f:
            self.assertNotIn("repos.list", f.read())


RECORD_CHROOT = r"""#!/usr/bin/python3 -I
import json, os, sys
with open(os.environ["NFUA_STANDIN"] + ".chroot", "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
sys.exit(int(os.environ.get("NFUA_CHROOT_RC", "0")))
"""


BOOT_CHROOT = r"""#!/usr/bin/python3 -I
import json, os, sys
with open(os.environ["NFUA_STANDIN"] + ".chroot", "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
if sys.argv[2:4] == ["dpkg-query", "-S"]:
    owner = os.environ.get("NFUA_THEME_OWNER", "nfua-boot-splash")
    if owner:
        print("%s: %s" % (owner, sys.argv[4]))
    sys.exit(0 if owner else 1)
sys.exit(int(os.environ.get("NFUA_CHROOT_RC", "0")))
"""


class BootSplash(unittest.TestCase):
    """The boot screen in the image: Plymouth + its text renderer listed, the pinned nfua-boot-splash
    theme (script module, logo sized to the screen) shipped by the nfua-boot-splash package in
    /usr/share/plymouth/themes/nfua and set as the default by hook 35 before hook 50 makes the live
    initramfs. Fake image, stand-in chroot that only records its calls (and answers dpkg-query -S)."""

    HOOK = os.path.join(paths.CONFIG, "hooks", "35-boot-splash.sh")
    THEMES = "usr/share/plymouth/themes"

    def setUp(self):
        import tempfile
        os.makedirs(paths.sub("tmp"), exist_ok=True)
        self.root = tempfile.mkdtemp(prefix="mmdebstrap.nfuatest-", dir=paths.sub("tmp"))
        self.tools = tempfile.mkdtemp(prefix="nfua-iso-hook35-", dir=paths.build_dir())
        os.makedirs(os.path.join(self.root, "etc"))
        os.makedirs(os.path.join(self.root, "usr/sbin"))
        open(os.path.join(self.root, "usr/sbin/plymouthd"), "w").close()
        self.bin = os.path.join(self.tools, "bin")
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "chroot"), "w") as f:
            f.write(BOOT_CHROOT)
        os.chmod(os.path.join(self.bin, "chroot"), 0o755)
        self.cfg = os.path.join(self.tools, "standin")
        self.owner = "nfua-boot-splash"

    def tearDown(self):
        import shutil
        for d in (self.root, self.tools):
            if d.startswith(paths.build_dir() + os.sep):
                shutil.rmtree(d, ignore_errors=True)

    def theme_src(self):
        return os.path.join(self.root, self.THEMES, "nfua")

    def pinned(self):
        """The pinned theme where the package puts it: the repo's own K1 staging (install.py --system
        --destdir) in a stand-in builder tree; the staged theme folder is copied into the fake image."""
        import shutil
        from nfua_iso import builder
        if not hasattr(BootSplash, "_staged"):
            try:
                rs = {r["name"]: r for r in sources.repos()}
                src = sources.export(rs["nfua-boot-splash"])
            except runner.BuildError as e:
                self.skipTest("pinned repos not available here: %s" % e)
            self.assertEqual(rs["nfua-boot-splash"]["stage"], "install")
            tree, binds = _standin_tree(self)
            lib = sources.export(rs["nfua-common"])                   # the pinned library, beside /usr
            out = paths.sub("stage", "nfua-boot-splash-test")
            builder.stage(tree, src, out, runner.log_path("stage-boot-splash-test"),
                          extra_binds=binds + [(lib, "/nfua-common", "ro")], env_extra={"NFUA_COMMON": "/nfua-common"})
            BootSplash._staged = os.path.join(out, self.THEMES, "nfua")
        shutil.copytree(BootSplash._staged, self.theme_src())
        return BootSplash._staged

    def run_hook(self, ok=True):
        import json
        import subprocess
        env = {"PATH": self.bin + ":/usr/bin:/bin", "LANG": "C", "NFUA_STANDIN": self.cfg,
               "NFUA_ISO_CONFIG": paths.CONFIG, "NFUA_ISO_BUILD": paths.build_dir(), "NFUA_THEME_OWNER": self.owner}
        r = subprocess.run(["sh", self.HOOK, self.root], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        calls = []
        if os.path.exists(self.cfg + ".chroot"):
            with open(self.cfg + ".chroot") as f:
                calls = [json.loads(l) for l in f]
            os.remove(self.cfg + ".chroot")
        return r, calls

    def test_plymouth_is_listed(self):
        for name in ("standard", "nvidia"):
            pkgs = config.packages(config.variant(name))
            self.assertIn("plymouth", pkgs, name)            # the script module (script.so) is in it
            self.assertIn("plymouth-label", pkgs, name)      # the text renderer for prompts and messages
        self.assertIn("nfua-boot-splash", config.package_list("nfua-os-desktop", folder="meta"))

    def test_hook_order(self):
        hooks = sorted(f for f in os.listdir(os.path.join(paths.CONFIG, "hooks")) if f.endswith(".sh"))
        i = hooks.index("35-boot-splash.sh")
        self.assertNotIn("30-nfua-repos.sh", hooks)                  # retired: the theme is a package
        self.assertGreater(hooks.index("50-live.sh"), i)             # the live initramfs is made after
        with open(os.path.join(paths.CONFIG, "hooks", "50-live.sh")) as f:
            live50 = f.read()
        self.assertIn("update-initramfs -u -k", live50)
        self.assertIn("update-initramfs -c -k", live50)

    def test_hook_sets_the_packaged_theme(self):
        src = self.pinned()
        before = {n: open(os.path.join(src, n), "rb").read() for n in os.listdir(src)}
        r, calls = self.run_hook()
        dst = self.theme_src()
        self.assertEqual({n: open(os.path.join(dst, n), "rb").read() for n in os.listdir(dst)}, before)   # untouched
        ply = "/" + self.THEMES + "/nfua/nfua.plymouth"
        self.assertEqual(calls, [[self.root, "dpkg-query", "-S", ply],
                                 [self.root, "update-alternatives", "--set", "default.plymouth", ply]])
        with open(os.path.join(dst, "nfua.script")) as f:
            script = f.read()
        self.assertIn("fun nfua_logo_size (height)", script)          # the size rule, not the 400 px 1:1 logo
        self.assertNotIn("watermark.png", before)
        self.assertIn("logo-200.png", before)
        self.assertIn("is the default boot screen", r.stdout)

    def test_hook_refuses_what_it_does_not_expect(self):
        import shutil
        self.pinned()
        src = self.theme_src()
        os.remove(os.path.join(self.root, "usr/sbin/plymouthd"))
        r, calls = self.run_hook(ok=False)
        self.assertIn("plymouth is not in the image", r.stderr)
        self.assertEqual(calls, [])
        open(os.path.join(self.root, "usr/sbin/plymouthd"), "w").close()
        self.owner = ""                                              # a theme no package owns (hook-copied)
        r, calls = self.run_hook(ok=False)
        self.assertIn("is not the nfua-boot-splash package's file", r.stderr)
        self.owner = "nfua-boot-splash"
        for name, change, err in (
                ("two-step", lambda: _sub(os.path.join(src, "nfua.plymouth"), "ModuleName=script", "ModuleName=two-step"),
                 "not the script theme"),
                ("link", lambda: os.symlink("/etc/passwd", os.path.join(src, "extra.png")), "not a regular file"),
                ("text", lambda: _write(os.path.join(src, "notes.txt"), "x"), "unexpected file"),
                ("not png", lambda: _write(os.path.join(src, "fake.png"), "GIF89a"), "is not a PNG")):
            shutil.rmtree(src)
            self.pinned()
            change()
            r, calls = self.run_hook(ok=False)
            self.assertIn(err, r.stderr, name)
            self.assertFalse([c for c in calls if "update-alternatives" in c], name)
        shutil.rmtree(src)
        r, calls = self.run_hook(ok=False)
        self.assertIn("is missing", r.stderr)
        r = subprocess_run_outside(self.HOOK)
        self.assertIn("refusing chroot path", r.stderr)


def _sub(path, old, new):
    with open(path) as f:
        text = f.read()
    with open(path, "w") as f:
        f.write(text.replace(old, new))


def _write(path, text):
    with open(path, "w") as f:
        f.write(text)


def subprocess_run_outside(hook):
    import subprocess
    env = {"PATH": "/usr/bin:/bin", "NFUA_ISO_CONFIG": paths.CONFIG, "NFUA_ISO_BUILD": paths.build_dir()}
    return subprocess.run(["sh", hook, "/tmp"], env=env, capture_output=True, text=True)


class GrubName(unittest.TestCase):
    """The installed system's GRUB says "NFUA OS": Calamares' grubcfg writes the branding's name into
    /etc/default/grub, the pinned nfua-hwsetup (defaults step) adds the grub.d drop-in that keeps it
    over later changes of that file, and the bootloader step (grub-mkconfig) runs after both. The live
    boot menu is the ISO's own and names no base distribution."""

    def test_calamares_writes_the_name_and_makes_the_menu_after_the_defaults(self):
        g = _yaml(os.path.join(CAL, "modules", "grubcfg.conf"))
        self.assertIs(g["keep_distributor"], False)                   # the branding's name replaces the line
        self.assertIs(g.get("prefer_grub_d", False), False)
        b = _yaml(os.path.join(CAL, "branding", "nfua", "branding.desc"))
        self.assertEqual(b["strings"]["bootloaderEntryName"], "NFUA OS")
        st = _yaml(os.path.join(CAL, "settings.conf"))
        execs = [m for phase in st["sequence"] for k, mods in phase.items() if k == "exec" for m in mods]
        d = execs.index("shellprocess@nfua-defaults")
        self.assertLess(d, execs.index("grubcfg"))
        self.assertLess(execs.index("grubcfg"), execs.index("bootloader"))   # bootloader runs grub-mkconfig

    def test_pinned_hwsetup_writes_the_name_dropin(self):
        import json
        import subprocess
        import tempfile
        try:
            rs = {r["name"]: r for r in sources.repos()}
            hw = sources.export(rs["nfua-hwsetup"])
            lib = sources.export(rs["nfua-common"])
        except runner.BuildError as e:
            self.skipTest("pinned repos not available here: %s" % e)
        os.makedirs(paths.sub("tmp"), exist_ok=True)
        root = tempfile.mkdtemp(prefix="calamares-root-nfuatest-", dir=paths.sub("tmp"))
        try:
            os.makedirs(os.path.join(root, "etc/default"))
            with open(os.path.join(root, "etc/default/grub"), "w") as f:
                f.write("GRUB_DEFAULT=0\nGRUB_DISTRIBUTOR='NFUA OS'\nGRUB_CMDLINE_LINUX_DEFAULT=\"quiet splash\"\n")
            env = {"PATH": "/usr/bin:/bin", "LANG": "C", "PYTHONPATH": lib, "HOME": root}
            p = subprocess.run([sys.executable, "-B", os.path.join(hw, "install.py"), "--distro", "--target", root,
                                "--ram-bytes", str(8 << 30), "--dry-run", "--json"], env=env, capture_output=True,
                               text=True)
            if p.returncode == 2 and "running system's own file system" in p.stdout + p.stderr:
                self.skipTest("the build folder is on the root file system here")
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            part = {x["id"]: x for x in json.loads(p.stdout)["parts"]}["distributor"]
            self.assertTrue(part["install"], part)
            files = {x["path"]: x["text"] for x in part["files"]}
            text = files["/etc/default/grub.d/60-nfua-distributor.cfg"]
            self.assertEqual([l for l in text.splitlines() if l and not l.startswith("#")],
                             ['GRUB_DISTRIBUTOR="NFUA OS"'])                 # nothing but the name
            self.assertIn("/etc/grub.d/06_nfua_menu_colors", files)
        finally:
            import shutil
            if os.path.realpath(root).startswith(paths.build_dir() + os.sep):
                shutil.rmtree(root, ignore_errors=True)

    def test_live_boot_menu_names_no_base_distribution(self):
        for name in ("standard", "nvidia"):
            cfg = iso.grub_cfg(config.variant(name))
            self.assertIn("NFUA OS", cfg)
            for word in ("ubuntu", "kubuntu", "debian"):
                self.assertNotIn(word, cfg.lower(), (name, word))


class DayOne(unittest.TestCase):
    """Wave B2 ISO Day-1 lists: printers / scanners / controllers / RAR (M-18), Flatpak (M-26), pkexec
    (X1), the base set without the subscription client (M-30)."""
    # the minimal meta-package's Depends (1.570.x) other than the subscription client; time-daemon: chrony
    MINIMAL = ("adduser", "apt", "bsdutils", "chrony", "console-setup", "debconf", "debconf-i18n", "dhcpcd-base",
               "e2fsprogs", "eject", "init", "iproute2", "iputils-ping", "kbd", "kmod", "less", "locales", "login",
               "lsb-release", "mawk", "mount", "netbase", "netcat-openbsd", "netplan.io", "passwd", "procps",
               "python3", "sensible-utils", "sudo", "sudo-rs", "tzdata", "ubuntu-keyring", "udev", "vim-tiny",
               "whiptail")
    NAGS = ("ubuntu-minimal", "ubuntu-pro-client", "ubuntu-advantage-tools", "ubuntu-pro-client-l10n",
            "ubuntu-pro-auto-attach", "motd-news-config", "landscape-common", "ubuntu-release-upgrader-core")

    def test_day_one_packages_in_every_image(self):
        for name in ("standard", "nvidia"):
            pk = config.packages(config.variant(name))
            for p in ("cups-browsed", "sane-airscan", "steam-devices", "7zip-rar", "unrar", "flatpak", "pkexec", "restic", "mangohud"):
                self.assertIn(p, pk, (name, p))
                self.assertNotIn(p, config.package_list("live-only"))
        self.assertNotIn("unrar-free", config.packages(config.variant("standard")))

    def test_no_subscription_client_and_the_rest_of_the_minimal_set(self):
        base = config.package_list("base")
        for p in self.MINIMAL:
            self.assertIn(p, base, p)
        never = config.package_list("never")
        for p in self.NAGS:
            self.assertIn(p, never, p)
        for name in ("standard", "nvidia"):
            self.assertFalse(set(config.packages(config.variant(name))) & set(self.NAGS))
        # the list check itself refuses a list that names one (the image gate refuses the package)
        v = dict(config.variant("standard"))
        v["lists"] = list(v["lists"]) + ["never"]
        with self.assertRaises(config.ConfigError):
            config.packages(v)

    def test_list_comments_name_no_brand(self):
        # the package names may stay; our comments describe the parts generically
        for f in ("base.list", "apps.list", "never.list", "desktop.list"):
            with open(os.path.join(paths.CONFIG, "packages", f)) as fh:
                comments = " ".join(l.split("#", 1)[1] for l in fh if "#" in l).lower()
            for word in ("steam", "valve", "canonical", "landscape", "rarlab"):
                self.assertNotIn(word, comments, (f, word))


FLATPAK_CHROOT = r"""#!/usr/bin/python3 -I
import json, os, sys
st = os.environ["NFUA_STANDIN"]
with open(st + ".chroot", "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
a = sys.argv[2:]
if a and a[0] == "curl":
    if os.environ.get("NFUA_CURL_FAIL"):
        sys.exit(22)
    with open(st + ".repo", "rb") as f:
        data = f.read()
    with open(sys.argv[1] + a[a.index("-o") + 1], "wb") as f:
        f.write(data)
elif a[:2] == ["flatpak", "remote-list"]:
    if os.environ.get("NFUA_FLATPAK_LIST_FAIL"):
        sys.exit(1)
"""


class Flatpak(unittest.TestCase):
    """M-26: flatpak + its main remote pre-enabled system-wide (/etc/flatpak/remotes.d), the remote's
    file downloaded at build time and checked against the pinned address and signing key."""

    HOOK = os.path.join(paths.CONFIG, "hooks", "25-flatpak.sh")

    def setUp(self):
        import tempfile
        os.makedirs(paths.sub("tmp"), exist_ok=True)
        self.root = tempfile.mkdtemp(prefix="mmdebstrap.nfuatest-", dir=paths.sub("tmp"))
        self.tools = tempfile.mkdtemp(prefix="nfua-iso-flatpak-", dir=paths.build_dir())
        for d in ("etc", "usr/bin", "tmp"):
            os.makedirs(os.path.join(self.root, d))
        with open(os.path.join(self.root, "usr/bin/flatpak"), "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(os.path.join(self.root, "usr/bin/flatpak"), 0o755)
        self.bin = os.path.join(self.tools, "bin")
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "chroot"), "w") as f:
            f.write(FLATPAK_CHROOT)
        os.chmod(os.path.join(self.bin, "chroot"), 0o755)
        # a copy of config/ (the hook finds the checker at $NFUA_ISO_CONFIG/../nfua_iso)
        import shutil
        self.config = os.path.join(self.tools, "repo", "config")
        shutil.copytree(paths.CONFIG, self.config)
        os.symlink(os.path.join(REPO, "nfua_iso"), os.path.join(self.tools, "repo", "nfua_iso"))
        self.cfg = os.path.join(self.tools, "standin")
        self.real = flatpakrepo.load(os.path.join(paths.CONFIG, "flatpak.toml"))
        self.repo, self.fpr = gate.fake_flatpakrepo(self.real["url"])
        with open(self.cfg + ".repo", "wb") as f:
            f.write(self.repo)

    tearDown = BootSplash.tearDown

    def pin(self, fpr):
        import re
        p = os.path.join(self.config, "flatpak.toml")
        with open(p, encoding="utf-8") as f:
            text = f.read()
        new, n = re.subn(r'(?m)^fingerprint = "[^"]*"$', 'fingerprint = "%s"' % fpr, text)
        self.assertEqual(n, 1, "one fingerprint line in %s" % p)
        with open(p, "w", encoding="utf-8") as f:
            f.write(new)

    def test_shipped_config_pins_the_verified_key(self):
        # compared with Flathub's published key by the user, 2026-11-27
        self.assertEqual(self.real["fingerprint"], "6E5C05D979C76DAF93C081354184DD4D907A7CAE")

    def run_hook(self, ok=True, **extra):
        import json
        import subprocess
        env = {"PATH": self.bin + ":/usr/bin:/bin", "LANG": "C", "NFUA_STANDIN": self.cfg,
               "NFUA_ISO_CONFIG": self.config, "NFUA_ISO_BUILD": paths.build_dir()}
        env.update(extra)
        r = subprocess.run(["sh", self.HOOK, self.root], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        calls = []
        if os.path.exists(self.cfg + ".chroot"):
            with open(self.cfg + ".chroot") as f:
                calls = [json.loads(l) for l in f]
        return r, calls

    def remote(self):
        return os.path.join(self.root, "etc/flatpak/remotes.d", self.real["name"] + ".flatpakrepo")

    def test_config_is_the_main_remote_over_https(self):
        c = self.real
        self.assertEqual((c["name"], c["url"]), ("flathub", "https://dl.flathub.org/repo/"))
        self.assertEqual(c["from"], "https://dl.flathub.org/repo/flathub.flatpakrepo")
        self.assertEqual(gate.FLATPAK_REMOTES, "etc/flatpak/remotes.d")

    def test_fingerprint_of_a_real_key(self):
        # the browser repository's key (config/keys), fingerprint in hook 20 / README
        with open(os.path.join(paths.CONFIG, "keys", "packages.mozilla.org.asc")) as f:
            body = f.read().split("\n\n", 1)[1].split("-----END", 1)[0]
        b64 = "".join(l for l in body.splitlines() if not l.startswith("="))
        self.assertEqual(flatpakrepo.fingerprint(b64), "35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3")
        with open(os.path.join(paths.CONFIG, "hooks", "20-firefox.sh")) as f:
            self.assertIn("35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3", f.read())

    def test_problems(self):
        cfg = dict(self.real, fingerprint=self.fpr)
        self.assertEqual(flatpakrepo.problems(self.repo, cfg), [])
        other, _f = gate.fake_flatpakrepo(self.real["url"], seed=b"other")
        bad = {"another key": other,
               "another address": self.repo.replace(self.real["url"].encode(), b"https://example.invalid/r/"),
               "a filter key": self.repo + b"Filter=/etc/x\n",
               "a second group": self.repo + b"[Other]\nx=1\n",
               "no key": b"[Flatpak Repo]\nUrl=" + self.real["url"].encode() + b"\n",
               "key not base64": self.repo.replace(b"GPGKey=", b"GPGKey=@@"),
               "binary": b"\0\1\2",
               "too large": self.repo + b"#" * flatpakrepo.MAX_SIZE}
        for what, data in bad.items():
            self.assertTrue(flatpakrepo.problems(data, cfg), what)
        unpinned = flatpakrepo.problems(self.repo, dict(self.real, fingerprint=""))
        self.assertEqual(len(unpinned), 1)
        self.assertIn("no signing key fingerprint pinned", unpinned[0])
        self.assertIn(self.fpr, unpinned[0])           # the message names the downloaded key

    def test_hook_writes_the_checked_remote(self):
        self.pin(self.fpr)
        r, calls = self.run_hook()
        with open(self.remote(), "rb") as f:
            self.assertEqual(f.read(), self.repo)
        self.assertEqual(oct(os.stat(self.remote()).st_mode & 0o777), "0o644")
        curl = [c for c in calls if c[1] == "curl"]
        self.assertEqual(len(curl), 1)
        self.assertIn("--proto", curl[0])
        self.assertEqual(curl[0][curl[0].index("--proto") + 1], "=https")
        self.assertEqual(curl[0][-1], self.real["from"])
        fl = [c for c in calls if c[1:3] == ["flatpak", "remote-list"]]
        self.assertEqual(fl, [[self.root, "flatpak", "remote-list", "--system"]])
        self.assertEqual(os.listdir(os.path.join(self.root, "tmp")), [])     # the download is gone

    def test_hook_stops_unpinned_on_another_key_or_no_download(self):
        self.pin("")                                    # no pin at all
        r, _c = self.run_hook(ok=False)
        self.assertIn("no signing key fingerprint pinned", r.stderr)
        self.assertFalse(os.path.exists(self.remote()))
        self.pin("0" * 40)
        r, _c = self.run_hook(ok=False)
        self.assertIn("is not the pinned", r.stderr)
        self.assertFalse(os.path.exists(self.remote()))
        r, _c = self.run_hook(ok=False, NFUA_CURL_FAIL="1")
        self.assertIn("could not download", r.stderr)

    def test_hook_needs_flatpak_in_the_image(self):
        self.pin(self.fpr)
        os.remove(os.path.join(self.root, "usr/bin/flatpak"))
        r, _c = self.run_hook(ok=False)
        self.assertIn("flatpak is not in the image", r.stderr)


MIMEAPPS = os.path.join(paths.CONFIG, "files", "common", "etc", "skel", ".config", "mimeapps.list")
# the default program per kind of file (M-27): .desktop id -> the types it must have
MIME_DEFAULTS = {
    "nfua-photoviewer.desktop": ("image/jpeg", "image/png", "image/gif", "image/webp", "image/svg+xml"),
    "nfua-notepad.desktop": ("text/plain", "text/x-log", "text/markdown", "application/json",
                             "text/x-python", "text/x-python3"),
    "mpv.desktop": ("video/mp4", "video/webm", "video/x-matroska", "audio/mpeg", "audio/flac"),
    "nfua-install.desktop": ("application/vnd.debian.binary-package", "application/vnd.appimage"),
    "nfua-games.desktop": ("application/x-msdownload", "application/x-msi"),
    "nfua-fontview.desktop": ("font/ttf", "font/otf"),
    "nfua-explorer.desktop": ("inode/directory", "application/zip", "application/x-7z-compressed", "application/x-tar"),
}
# where each NFUA id is made (repo, committed file, the text that names the id there); checked
# read-only against the repos' main branch when they are next to this one
MIME_SOURCES = {
    "nfua-photoviewer.desktop": ("nfua-photoviewer", "install.py", ('APP = "nfua-photoviewer"', 'APP_ID = APP + ".desktop"',
                                                                   "ins.desktop_entry(APP,")),
    "nfua-notepad.desktop": ("nfua-notepad", "install.py", ('APP = "nfua-notepad"', "i.desktop_entry(APP,")),
    "nfua-install.desktop": ("nfua-install", "nfua_install/opener.py", ('DESKTOP_ID = "nfua-install.desktop"',)),
    "nfua-games.desktop": ("nfua-games", "nfua_games/__init__.py", ('APP = "nfua-games"',)),
    "nfua-fontview.desktop": ("nfua-fontmgr", "install.py", ('VIEWER = "nfua-fontview"', "ins.desktop_entry(VIEWER,")),
    "nfua-explorer.desktop": ("nfua-explorer", "launcher/nfua-explorer.desktop", ("[Desktop Entry]",)),
}


def _mimeapps():
    out, group = {}, None
    with open(MIMEAPPS, encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if s.startswith("["):
                group = s
                continue
            k, v = s.split("=", 1)
            out.setdefault(group, {})[k] = [x for x in v.split(";") if x]
    return out


def _repo_file(repo, rel):
    """REPO's committed REL on its main folder's HEAD (read-only), or None when not here."""
    import subprocess
    for base in sources.apps_dirs():
        d = os.path.join(base, repo)
        if os.path.isdir(d):
            r = subprocess.run(["git", "-C", d, "show", "HEAD:" + rel], capture_output=True, text=True)
            if r.returncode == 0:
                return r.stdout
    return None


def _mime_types_in(text):
    """Every MIME type named in a source text (MimeType= lines or quoted "a/b;c/d;" strings)."""
    import re
    return set(re.findall(r"(?<![A-Za-z0-9.+-])((?:application|audio|font|image|inode|text|video)/[A-Za-z0-9.+-]+)", text))


class MimeDefaults(unittest.TestCase):
    """M-27: /etc/skel/.config/mimeapps.list gives every new account the NFUA programs (and the media
    player) as defaults; the ids are the real .desktop files of the apps."""

    def test_groups_and_values(self):
        doc = _mimeapps()
        self.assertEqual(list(doc), ["[Default Applications]"])
        d = doc["[Default Applications]"]
        for t, ids in d.items():
            self.assertEqual(len(ids), 1, t)
            self.assertIn(ids[0], MIME_DEFAULTS, t)
        for app, types in MIME_DEFAULTS.items():
            for t in types:
                self.assertEqual(d.get(t), [app], t)
        for t, ids in d.items():
            if ids == ["nfua-photoviewer.desktop"]:
                self.assertTrue(t.startswith("image/"), t)
            if ids == ["mpv.desktop"]:
                self.assertTrue(t.startswith(("audio/", "video/")), t)
            if ids == ["nfua-fontview.desktop"]:
                self.assertTrue(t.startswith(("font/", "application/")), t)

    def test_in_every_image_not_live_only(self):
        with open(os.path.join(paths.CONFIG, "hooks", "10-files.sh")) as f:
            self.assertIn('"$NFUA_ISO_CONFIG/files/common/."', f.read())
        self.assertFalse(os.path.exists(os.path.join(LIVE, "etc", "skel")))
        self.assertIn("mpv", config.package_list("apps"))       # the archive package that has mpv.desktop

    def test_ids_are_the_apps_real_desktop_files(self):
        d = _mimeapps()["[Default Applications]"]
        checked = 0
        for app, (repo, rel, needles) in MIME_SOURCES.items():
            text = _repo_file(repo, rel)
            if text is None:
                continue
            checked += 1
            for n in needles:
                self.assertIn(n, text, (repo, rel, n))
            if app == "nfua-photoviewer.desktop":
                continue                                    # its types come from the MIME database
            claimed = _mime_types_in(text)
            if app == "nfua-games.desktop":
                claimed = _mime_types_in(_repo_file(repo, "install.py") or "")
            if app == "nfua-install.desktop":
                self.assertIn('MimeType=";".join(opener.TYPES)', _repo_file(repo, "install.py") or "")
            for t, ids in d.items():
                if ids == [app]:
                    self.assertIn(t, claimed, (app, t))     # the app's own entry lists the type
        if not checked:
            self.skipTest("the app repos are not next to this one")


CLOCK_STANDIN = r"""#!/usr/bin/python3 -I
import json, os, sys
st = os.environ["NFUA_STANDIN"]
tool = os.path.basename(sys.argv[0])
with open(st + ".log", "a") as f:
    f.write(json.dumps([tool] + sys.argv[1:]) + "\n")
with open(st) as f:
    cfg = json.load(f)
if tool == "os-prober":
    sys.stdout.write(cfg.get("probed", ""))
elif tool == "timedatectl":
    print(cfg.get("synced", "no"))
elif tool == "hwclock":
    sys.exit(cfg.get("hwclock_rc", 0))
"""
# os-prober lines (DEVICE[@LOADER]:LONG NAME:SHORT NAME:TYPE): the types decide, not the names
PROBE_EFI = "/dev/vda1@/efi/Vendor/Boot/bootmgfw.efi:Other Boot Manager:Other:efi\n"
PROBE_CHAIN = "/dev/vda1:Other System 10:Other:chain\n"
PROBE_UNIX = ("/dev/vda2:Another Linux 42:Another:linux\n/dev/vda3:Unix-like 15:Unix:macosx\n"
              "/dev/vda4:GNU:GNU:hurd\n")


class Clock(unittest.TestCase):
    """M-17: install-step clock (after Calamares' hwclock): another system that keeps the hardware
    clock in local time makes the installed system read it as local time (/etc/adjtime LOCAL);
    otherwise UTC stays. Stand-in os-prober / timedatectl / hwclock (never the real clock)."""

    TOOLS = ("os-prober", "timedatectl", "hwclock")

    def setUp(self):
        import json
        import shutil
        import tempfile
        self.root = tempfile.mkdtemp(prefix="calamares-root-nfuatest-", dir="/tmp")
        self.tools = tempfile.mkdtemp(prefix="nfua-iso-clock-", dir=paths.build_dir())
        os.makedirs(os.path.join(self.root, "etc"))
        os.makedirs(os.path.join(self.root, "boot/efi/EFI/ubuntu"))
        self.bin = os.path.join(self.tools, "bin")
        os.makedirs(self.bin)
        for t in self.TOOLS:
            with open(os.path.join(self.bin, t), "w") as f:
                f.write(CLOCK_STANDIN)
            os.chmod(os.path.join(self.bin, t), 0o755)
        self.path = self.bin + ":/usr/bin:/bin"
        for t in self.TOOLS:                                   # never the real tools
            self.assertEqual(shutil.which(t, path=self.path), os.path.join(self.bin, t))
        self.cfg = os.path.join(self.tools, "standin.json")
        self.state()

    tearDown = EfiFinish.tearDown

    def state(self, **kw):
        import json
        with open(self.cfg, "w") as f:
            json.dump(kw, f)

    def run_step(self, path=None):
        import json
        import subprocess
        step = os.path.join(LIVE, "usr", "libexec", "nfua-live", "install-step")
        env = {"PATH": path or self.path, "LANG": "C", "NFUA_STANDIN": self.cfg}
        r = subprocess.run(["sh", step, "clock", self.root], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = []
        if os.path.exists(self.cfg + ".log"):
            with open(self.cfg + ".log") as f:
                calls = [json.loads(l) for l in f]
        return r, calls

    def read(self, rel):
        p = os.path.join(self.root, rel)
        if not os.path.exists(p):
            return None
        with open(p) as f:
            return f.read()

    def hwclock(self, calls):
        return [c for c in calls if c[0] == "hwclock"]

    def test_no_other_system_keeps_utc(self):
        r, calls = self.run_step()
        self.assertIsNone(self.read("etc/adjtime"))
        self.assertEqual(self.read("var/lib/nfua-install/clock.record"), "rtc utc\n")
        self.assertEqual(self.hwclock(calls), [])
        self.assertIn("the clock stays in UTC", self.read("var/log/nfua-install.log"))

    def test_other_unix_like_systems_keep_utc(self):
        self.state(probed=PROBE_UNIX, synced="yes")
        _r, calls = self.run_step()
        self.assertIsNone(self.read("etc/adjtime"))
        self.assertEqual(self.hwclock(calls), [])

    def test_a_boot_manager_system_makes_the_clock_local(self):
        for probed in (PROBE_EFI, PROBE_CHAIN, PROBE_UNIX + PROBE_CHAIN):
            os.path.exists(self.cfg + ".log") and os.remove(self.cfg + ".log")
            os.path.exists(os.path.join(self.root, "etc/adjtime")) and os.remove(os.path.join(self.root, "etc/adjtime"))
            self.state(probed=probed, synced="yes")
            _r, calls = self.run_step()
            self.assertEqual(self.read("etc/adjtime"), "0.0 0 0.0\n0\nLOCAL\n", probed)
            rec = self.read("var/lib/nfua-install/clock.record")
            self.assertTrue(rec.startswith("rtc local\nfound /dev/vda1 ("), rec)
            self.assertIn("hwclock local", rec)
            self.assertEqual(self.hwclock(calls), [["hwclock", "--systohc", "--localtime", "--noadjfile"]])

    def test_unsynchronized_time_leaves_the_clock_alone(self):
        self.state(probed=PROBE_EFI, synced="no")
        _r, calls = self.run_step()
        self.assertEqual(self.read("etc/adjtime"), "0.0 0 0.0\n0\nLOCAL\n")
        self.assertEqual(self.hwclock(calls), [])
        self.assertIn("hwclock kept", self.read("var/lib/nfua-install/clock.record"))

    def test_boot_manager_file_on_the_target_esp(self):
        d = os.path.join(self.root, "boot/efi/EFI/Vendor/Boot")
        os.makedirs(d)
        open(os.path.join(d, "BOOTMGFW.EFI"), "w").close()     # FAT keeps any case
        _r, _calls = self.run_step()
        self.assertEqual(self.read("etc/adjtime"), "0.0 0 0.0\n0\nLOCAL\n")
        self.assertIn("its boot manager on this EFI partition", self.read("var/lib/nfua-install/clock.record"))

    def test_drift_lines_of_an_existing_adjtime_are_kept(self):
        with open(os.path.join(self.root, "etc/adjtime"), "w") as f:
            f.write("0.012 1700000000 0.0\n1700000000\nUTC\n")
        self.state(probed=PROBE_CHAIN)
        self.run_step()
        self.assertEqual(self.read("etc/adjtime"), "0.012 1700000000 0.0\n1700000000\nLOCAL\n")

    def test_failed_clock_write_is_warned_never_fatal(self):
        self.state(probed=PROBE_CHAIN, synced="yes", hwclock_rc=1)
        r, _calls = self.run_step()
        self.assertIn("could not be written", r.stderr)
        self.assertEqual(self.read("etc/adjtime"), "0.0 0 0.0\n0\nLOCAL\n")

    def test_without_os_prober_the_esp_still_counts(self):
        os.remove(os.path.join(self.bin, "os-prober"))
        nobin = os.path.join(self.tools, "nobin")
        os.makedirs(nobin)
        for t in ("sh", "awk", "sed", "find", "head", "mkdir", "mv", "cat", "printf", "echo", "readlink", "tr", "grep",
                  "cut", "rm", "basename"):
            import shutil
            real = shutil.which(t, path="/usr/bin:/bin")
            if real:
                os.symlink(real, os.path.join(nobin, t))
        path = self.bin + ":" + nobin
        import shutil
        self.assertIsNone(shutil.which("os-prober", path=path))
        r, _calls = self.run_step(path=path)
        self.assertIn("os-prober is missing", r.stderr)
        self.assertEqual(self.read("var/lib/nfua-install/clock.record"), "rtc utc\n")

    def test_runs_after_hwclock_and_the_copy(self):
        seq = _yaml(os.path.join(CAL, "settings.conf"))["sequence"]
        ex = [s for s in seq if "exec" in s][0]["exec"]
        i = ex.index("shellprocess@nfua-clock")
        self.assertEqual(ex[i - 1], "hwclock")
        self.assertLess(ex.index("unpackfs"), i)
        self.assertLess(i, ex.index("shellprocess@nfua-removelive"))
        inst = {x["id"]: x for x in _yaml(os.path.join(CAL, "settings.conf"))["instances"]}
        self.assertEqual(inst["nfua-clock"]["config"], "shellprocess-nfua-clock.conf")
        c = _yaml(os.path.join(CAL, "modules", "shellprocess-nfua-clock.conf"))
        self.assertIs(c["dontChroot"], True)
        self.assertEqual(c["script"][0]["command"], "/usr/libexec/nfua-live/install-step clock ${ROOT}")
        self.assertIn("os-prober", config.package_list("base"))


INSTALL_OS_STANDIN = r"""#!/usr/bin/python3 -I
import json, os, sys
st = os.environ["NFUA_STANDIN"]
tool = os.path.basename(sys.argv[0])
with open(st + ".log", "a") as f:
    f.write(json.dumps([tool] + sys.argv[1:]) + "\n")
if tool == "sudo":
    sys.exit(0 if os.environ.get("NFUA_SUDO_OK") else 1)
if tool == "pkexec":
    sys.exit(int(os.environ.get("NFUA_PKEXEC_RC", "0")))
"""


class InstallOs(unittest.TestCase):
    """X1: "Install NFUA OS" starts the installer through the live user's password-free sudo, else
    through polkit (pkexec), and says so when neither works (never silently nothing)."""

    def setUp(self):
        import tempfile
        self.tools = tempfile.mkdtemp(prefix="nfua-iso-installos-", dir=paths.build_dir())
        self.bin = os.path.join(self.tools, "bin")
        os.makedirs(self.bin)
        for t in ("sudo", "pkexec", "xmessage", "calamares"):
            with open(os.path.join(self.bin, t), "w") as f:
                f.write(INSTALL_OS_STANDIN)
            os.chmod(os.path.join(self.bin, t), 0o755)
        self.cfg = os.path.join(self.tools, "standin")
        import shutil
        for t in ("sudo", "pkexec", "xmessage", "calamares"):
            self.assertEqual(shutil.which(t, path=self.bin + ":/usr/bin:/bin"), os.path.join(self.bin, t))

    def tearDown(self):
        import shutil
        if self.tools.startswith(paths.build_dir() + os.sep):
            shutil.rmtree(self.tools, ignore_errors=True)

    def run_it(self, **extra):
        import json
        import subprocess
        env = {"PATH": self.bin + ":/usr/bin:/bin", "LANG": "C", "NFUA_STANDIN": self.cfg, "DISPLAY": ":123"}
        env.update(extra)
        r = subprocess.run(["sh", os.path.join(LIVE, "usr/libexec/nfua-live/install-os")], env=env,
                           capture_output=True, text=True)
        with open(self.cfg + ".log") as f:
            return r, [json.loads(l) for l in f]

    def test_password_free_sudo(self):
        r, calls = self.run_it(
            NFUA_SUDO_OK="1",
            QT_SCREEN_SCALE_FACTORS="2",
            QT_FONT_DPI="192",
            QT_AUTO_SCREEN_SCALE_FACTOR="0",
            QT_QPA_PLATFORMTHEME="qt6ct",
            XCURSOR_SIZE="48",
        )
        self.assertEqual(r.returncode, 0)
        self.assertEqual(calls[-1][0], "sudo")
        self.assertIn("calamares", calls[-1])
        preserve = [a for a in calls[-1] if a.startswith("--preserve-env=")]
        self.assertEqual(len(preserve), 1, calls[-1])
        for k in ("QT_SCREEN_SCALE_FACTORS", "QT_FONT_DPI", "QT_AUTO_SCREEN_SCALE_FACTOR",
                  "QT_QPA_PLATFORMTHEME", "XDG_CONFIG_DIRS", "XCURSOR_SIZE"):
            self.assertIn(k, preserve[0])
        self.assertNotIn("pkexec", [c[0] for c in calls])

    def test_polkit_when_sudo_asks_for_a_password(self):
        r, calls = self.run_it(
            QT_SCREEN_SCALE_FACTORS="2",
            QT_FONT_DPI="192",
            QT_AUTO_SCREEN_SCALE_FACTOR="0",
            QT_QPA_PLATFORMTHEME="qt6ct",
            XDG_CONFIG_DIRS="/etc/xdg/xdg-nfua:/etc/xdg",
            XCURSOR_SIZE="48",
        )
        self.assertEqual(r.returncode, 0)
        pk = [c for c in calls if c[0] == "pkexec"]
        self.assertEqual(pk, [[
            "pkexec", "env",
            "DISPLAY=:123",
            "XAUTHORITY=",
            "LANG=C",
            "XDG_CONFIG_DIRS=/etc/xdg/xdg-nfua:/etc/xdg",
            "QT_SCREEN_SCALE_FACTORS=2",
            "QT_FONT_DPI=192",
            "QT_AUTO_SCREEN_SCALE_FACTOR=0",
            "QT_QPA_PLATFORMTHEME=qt6ct",
            "XCURSOR_SIZE=48",
            "calamares",
        ]])
        self.assertNotIn("xmessage", [c[0] for c in calls])

    def test_dismissed_or_refused_prompt_is_told(self):
        for rc, why in (("126", "the password prompt was closed"), ("127", "the administrator password was not given")):
            if os.path.exists(self.cfg + ".log"):
                os.remove(self.cfg + ".log")
            r, calls = self.run_it(NFUA_PKEXEC_RC=rc)
            self.assertEqual(r.returncode, 1)
            self.assertIn(why, r.stderr)
            msg = [c for c in calls if c[0] == "xmessage"]
            self.assertEqual(len(msg), 1)
            self.assertIn(why, msg[0][-1])

    def test_installer_exit_is_passed_on_without_a_message(self):
        r, calls = self.run_it(NFUA_PKEXEC_RC="5")
        self.assertEqual(r.returncode, 5)
        self.assertNotIn("xmessage", [c[0] for c in calls])


RELEASE = os.path.join(REPO, "debs", "nfua-release")
RELEASE_COPIED = ("/etc/lsb-release", "/etc/issue", "/etc/issue.net", "/etc/legal")
BASE_FILES = {"/usr/lib/os-release": 'PRETTY_NAME="Base 26.04"\nNAME="Base"\nID=base\n',
              "/etc/lsb-release": "DISTRIB_ID=Base\n", "/etc/issue": "Base 26.04 \\n \\l\n\n",
              "/etc/issue.net": "Base 26.04\n", "/etc/legal": "Base legal note\n",
              "/etc/update-motd.d/10-help-text": "#!/bin/sh\nprintf 'base help links'\n",
              "/etc/update-motd.d/00-header": "#!/bin/sh\nprintf 'Welcome'\n"}


class NfuaRelease(unittest.TestCase):
    """M-25 / M-30: the nfua-release package (ISO only): built and linted here, its maintainer scripts
    run against a fake root (DPKG_ROOT, its own dpkg database) with the real dpkg-divert, which as a
    normal user cannot change this computer's database (checked unchanged). Never installed here."""

    @classmethod
    def setUpClass(cls):
        import tempfile
        os.makedirs(paths.sub("tmp"), exist_ok=True)
        cls.out = tempfile.mkdtemp(prefix="nfua-iso-debs-", dir=paths.build_dir())
        cls.deb = debs.build("nfua-release", cls.out)

    @classmethod
    def tearDownClass(cls):
        import shutil
        if cls.out.startswith(paths.build_dir() + os.sep):
            shutil.rmtree(cls.out, ignore_errors=True)

    def setUp(self):
        import tempfile
        self.root = tempfile.mkdtemp(prefix="nfua-iso-fakeroot-", dir=paths.build_dir())
        os.makedirs(os.path.join(self.root, "var/lib/dpkg/info"))
        open(os.path.join(self.root, "var/lib/dpkg/diversions"), "w").close()
        open(os.path.join(self.root, "var/lib/dpkg/status"), "w").close()
        for p, text in BASE_FILES.items():
            self.put(p, text)
        os.symlink("../usr/lib/os-release", os.path.join(self.root, "etc/os-release"))
        with open(os.path.join(self.root, "var/lib/dpkg/info/base-files.list"), "w") as f:
            f.write("".join(p + "\n" for p in BASE_FILES))
        self.ctl = self.root + ".ctl"
        import subprocess
        subprocess.run(["dpkg-deb", "-e", self.deb, self.ctl], check=True)
        self.host = self.host_db()

    def tearDown(self):
        import shutil
        for d in (self.root, self.ctl):
            if os.path.realpath(d).startswith(paths.build_dir() + os.sep):
                shutil.rmtree(d, ignore_errors=True)
        self.assertEqual(self.host_db(), self.host)              # this computer's dpkg database

    @staticmethod
    def host_db():
        import hashlib
        try:
            with open("/var/lib/dpkg/diversions", "rb") as f:
                return hashlib.sha256(f.read()).hexdigest()
        except OSError:
            return None

    def put(self, p, text):
        q = os.path.join(self.root, p.lstrip("/"))
        os.makedirs(os.path.dirname(q), exist_ok=True)
        with open(q, "w") as f:
            f.write(text)

    def read(self, p):
        q = os.path.join(self.root, p.lstrip("/"))
        if not os.path.lexists(q):
            return None
        if os.path.islink(q):
            return "-> " + os.readlink(q)
        with open(q) as f:
            return f.read()

    def read_bytes(self, p):
        q = os.path.join(self.root, p.lstrip("/"))
        if not os.path.lexists(q):
            return None
        with open(q, "rb") as f:
            return f.read()

    def script(self, name, *args, ok=True):
        import subprocess
        env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "DPKG_ROOT": self.root,
               "DPKG_ADMINDIR": os.path.join(self.root, "var/lib/dpkg"), "DPKG_MAINTSCRIPT_PACKAGE": "nfua-release"}
        r = subprocess.run(["sh", os.path.join(self.ctl, name)] + list(args), env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        return r

    def unpack(self):
        """What dpkg does between preinst and postinst: the package's files in place."""
        import subprocess
        subprocess.run(["dpkg-deb", "-x", self.deb, self.root], check=True)

    def remove_files(self):
        """What dpkg does before postrm remove: the package's own files go."""
        import subprocess
        names = subprocess.run(["dpkg-deb", "-c", self.deb], capture_output=True, text=True, check=True).stdout
        files = [l.split(None, 5)[5][1:] for l in names.splitlines() if l.startswith("-")]
        for f in files:
            os.remove(os.path.join(self.root, f.lstrip("/")))
        return files

    def diversions(self):
        import subprocess
        r = subprocess.run(["dpkg-divert", "--list"], capture_output=True, text=True,
                           env={"PATH": "/usr/bin:/bin", "DPKG_ROOT": self.root})
        return sorted(r.stdout.splitlines())

    def install(self):
        self.script("preinst", "install")
        self.unpack()
        self.script("postinst", "configure")

    def test_built_and_lint_clean(self):
        self.assertEqual(debs.lint(self.deb), [])
        self.assertEqual(os.path.basename(self.deb), "nfua-release_26.04~beta1.3_all.deb")
        self.assertEqual(debs.names(), ["nfua-calamares-settings", "nfua-keyring", "nfua-live",
                                        "nfua-os-desktop", "nfua-os-nvidia", "nfua-release"])

    def test_lint_catches_broken_packages(self):
        import shutil
        import tempfile
        src = tempfile.mkdtemp(prefix="nfua-iso-debsrc-", dir=paths.build_dir())
        try:
            for what, change in (("no Description", lambda d: _sub(os.path.join(d, "DEBIAN/control"), "Description:", "X-Text:")),
                                 ("script syntax", lambda d: _write(os.path.join(d, "DEBIAN/postinst"), "#!/bin/sh\nset -e\nif then\n")),
                                 ("no set -e", lambda d: _write(os.path.join(d, "DEBIAN/postrm"), "#!/bin/sh\nexit 0\n")),
                                 ("a conffile", lambda d: (os.makedirs(os.path.join(d, "etc"), exist_ok=True),
                                                            _write(os.path.join(d, "etc/issue"), "x\n"))),
                                 ("outside the allowed places", lambda d: (os.makedirs(os.path.join(d, "opt"), exist_ok=True),
                                                                           _write(os.path.join(d, "opt/x"), "x\n")))):
                d = os.path.join(src, "nfua-release")
                shutil.rmtree(d, ignore_errors=True)
                shutil.copytree(RELEASE, d)
                change(d)
                out = os.path.join(src, "out")
                os.makedirs(out, exist_ok=True)
                try:
                    deb = debs.build("nfua-release", out, src_root=src)
                except runner.BuildError:
                    continue                                     # refused at build time already
                self.assertTrue(debs.lint(deb), what)
        finally:
            if src.startswith(paths.build_dir() + os.sep):
                shutil.rmtree(src, ignore_errors=True)

    def test_identity_files(self):
        with open(os.path.join(RELEASE, "usr/lib/os-release")) as f:
            rel = gate.os_release(f.read())
        self.assertEqual({k: rel.get(k) for k in gate.RELEASE_FIELDS}, gate.RELEASE_FIELDS)
        self.assertEqual(rel["VERSION_ID"], "26.04")
        self.assertEqual(rel["VERSION"], "26.04 Beta (resolute)")
        for p in RELEASE_COPIED:
            with open(os.path.join(RELEASE, "usr/share/nfua-release" + p)) as f:
                text = f.read()
            self.assertTrue("NFUA OS" in text or "DISTRIB_ID=NFUAOS" in text, p)
            self.assertNotIn("ubuntu", text.lower(), p)
        with open(os.path.join(RELEASE, "usr/share/nfua-release/etc/issue")) as f:
            self.assertEqual(f.read(), "NFUA OS 26.04 Beta \\n \\l\n\n")
        with open(os.path.join(RELEASE, "usr/share/nfua-release/etc/issue.net")) as f:
            self.assertEqual(f.read().strip(), "NFUA OS 26.04 Beta")
        # the diverted lists of the three scripts and the gate agree
        for s in ("preinst", "postrm"):
            with open(os.path.join(RELEASE, "DEBIAN", s)) as f:
                self.assertIn('DIVERTED="%s"' % " ".join(gate.RELEASE_DIVERTED), f.read(), s)
        for s in ("postinst", "postrm"):
            with open(os.path.join(RELEASE, "DEBIAN", s)) as f:
                self.assertIn('COPIED="%s"' % " ".join(RELEASE_COPIED), f.read(), s)

    def test_install_diverts_and_names_the_system(self):
        import subprocess
        kr_deb = debs.build("nfua-keyring", self.out)
        self.install()
        subprocess.run(["dpkg-deb", "-x", kr_deb, self.root], check=True)
        kr_ctl = self.root + ".krctl"
        subprocess.run(["dpkg-deb", "-e", kr_deb, kr_ctl], check=True)
        subprocess.run(["sh", os.path.join(kr_ctl, "postinst"), "configure"],
                       env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "DPKG_ROOT": self.root},
                       check=True)
        import shutil
        shutil.rmtree(kr_ctl, ignore_errors=True)
        self.assertEqual(self.diversions(), sorted(
            "diversion of %s to /usr/lib/nfua-release/base-files%s by nfua-release" % (p, p) for p in gate.RELEASE_DIVERTED))
        for p in gate.RELEASE_DIVERTED:
            self.assertEqual(self.read("/usr/lib/nfua-release/base-files" + p), BASE_FILES[p], p)
        self.assertEqual(self.read("/etc/os-release"), "-> ../usr/lib/os-release")
        self.assertEqual(gate.os_release(self.read("/usr/lib/os-release"))["ID"], "nfuaos")
        for p in RELEASE_COPIED:
            with open(os.path.join(RELEASE, "usr/share/nfua-release" + p)) as f:
                self.assertEqual(self.read(p), f.read(), p)
        self.assertIsNone(self.read("/etc/update-motd.d/10-help-text"))      # help links gone
        self.assertIsNotNone(self.read("/etc/update-motd.d/00-header"))       # "Welcome to <lsb-release>"
        self.assertEqual(self.read("/etc/systemd/system/motd-news.timer"), "-> /dev/null")
        self.assertEqual(self.read("/usr/share/keyrings/nfuaos.gpg"), "-> nfuaos-archive-keyring.gpg")
        src = self.read("/etc/apt/sources.list.d/nfuaos.sources")
        self.assertIn("Enabled: yes", src)
        self.assertIn("Architectures: amd64", src)
        self.assertIn("https://dl.nfuaos.org/apt", src)
        self.assertIn("/usr/share/keyrings/nfuaos-archive-keyring.gpg", src)
        pin = self.read("/etc/apt/preferences.d/nfuaos-pin")
        with open(os.path.join(RELEASE, "usr/share/nfua-release/etc/apt/preferences.d/nfuaos-pin")) as f:
            self.assertEqual(pin, f.read())
        # the image gate's view of the result
        files = {p: self.read_bytes("/" + p) for p in gate.RELEASE_FILES + gate.RELEASE_GONE}
        with open(os.path.join(self.root, "var/lib/dpkg/diversions")) as f:
            self.assertEqual(gate.release_problems(files, f.read()), [])

    def test_removal_restores_the_originals(self):
        self.install()
        self.remove_files()
        self.script("postrm", "remove")
        self.script("postrm", "purge")
        self.assertEqual(self.diversions(), [])
        for p, text in BASE_FILES.items():
            self.assertEqual(self.read(p), text, p)
        self.assertIsNone(self.read("/etc/systemd/system/motd-news.timer"))
        self.assertIsNone(self.read("/etc/apt/sources.list.d/nfuaos.sources"))
        self.assertIsNone(self.read("/etc/apt/preferences.d/nfuaos-pin"))
        self.assertIsNone(self.read("/usr/share/keyrings/nfuaos.gpg"))
        for gone in ("usr/lib/nfua-release", "var/lib/nfua-release", "var/backups/nfua-release"):
            self.assertFalse(os.path.lexists(os.path.join(self.root, gone)), gone)

    def test_base_files_update_while_diverted_comes_back_on_removal(self):
        self.install()
        self.put("/usr/lib/nfua-release/base-files/etc/issue", "Base 26.04.2 \\n \\l\n\n")   # dpkg's diverted write
        self.remove_files()
        self.script("postrm", "remove")
        self.assertEqual(self.read("/etc/issue"), "Base 26.04.2 \\n \\l\n\n")

    def test_hand_edits_are_kept(self):
        self.install()
        self.put("/etc/issue", "my own login line\n")
        self.put("/etc/apt/sources.list.d/nfuaos.sources", "Enabled: yes\n")
        self.put("/etc/apt/preferences.d/nfuaos-pin", "Package: *\nPin-Priority: 100\n")
        self.script("preinst", "upgrade", "1.4")                # an upgrade leaves the edit
        self.unpack()
        r = self.script("postinst", "configure", "1.4")
        self.assertIn("/etc/issue was changed by hand", r.stderr)
        self.assertIn("/etc/apt/preferences.d/nfuaos-pin was changed by hand", r.stderr)
        self.assertEqual(self.read("/etc/issue"), "my own login line\n")
        self.assertEqual(self.read("/etc/apt/sources.list.d/nfuaos.sources"), "Enabled: yes\n")
        self.assertEqual(self.read("/etc/apt/preferences.d/nfuaos-pin"), "Package: *\nPin-Priority: 100\n")
        self.remove_files()
        r = self.script("postrm", "remove")
        self.assertIn("kept as /var/backups/nfua-release/etc/issue", r.stderr)
        self.assertEqual(self.read("/var/backups/nfua-release/etc/issue"), "my own login line\n")
        self.assertEqual(self.read("/var/backups/nfua-release/etc/apt/sources.list.d/nfuaos.sources"), "Enabled: yes\n")
        self.assertEqual(self.read("/var/backups/nfua-release/etc/apt/preferences.d/nfuaos-pin"),
                         "Package: *\nPin-Priority: 100\n")
        self.assertEqual(self.read("/etc/issue"), BASE_FILES["/etc/issue"])

    def test_unmodified_pin_updates_on_upgrade_and_removes_on_purge(self):
        import hashlib
        self.install()
        stale = "Package: *\nPin: release o=NFUA OS\nPin-Priority: -1\n"
        self.put("/etc/apt/preferences.d/nfuaos-pin", stale)
        self.put("/var/lib/nfua-release/etc_apt_preferences.d_nfuaos-pin.sha256",
                 hashlib.sha256(stale.encode()).hexdigest() + "\n")
        self.script("preinst", "upgrade", "1.4")
        self.unpack()
        r = self.script("postinst", "configure", "1.4")
        self.assertNotIn("nfuaos-pin was changed by hand", r.stderr)
        with open(os.path.join(RELEASE, "usr/share/nfua-release/etc/apt/preferences.d/nfuaos-pin")) as f:
            expected = f.read()
        self.assertEqual(self.read("/etc/apt/preferences.d/nfuaos-pin"), expected)
        self.remove_files()
        self.script("postrm", "remove")
        self.assertIsNone(self.read("/etc/apt/preferences.d/nfuaos-pin"))
        self.script("postrm", "purge")
        self.assertFalse(os.path.lexists(os.path.join(self.root, "var/lib/nfua-release")))

    def test_nfuaos_pin_apt_cache_policy(self):
        import hashlib
        import re
        import shutil
        import subprocess
        import tempfile
        if not shutil.which("apt-cache") or not shutil.which("apt-get"):
            self.skipTest("apt-cache/apt-get missing")
        with tempfile.TemporaryDirectory(prefix="nfua-iso-aptpin-", dir=paths.build_dir()) as d:
            for sub in ("etc/apt/sources.list.d", "etc/apt/preferences.d", "var/lib/apt/lists/partial",
                        "var/lib/dpkg", "var/cache/apt/archives/partial"):
                os.makedirs(os.path.join(d, sub), exist_ok=True)
            open(os.path.join(d, "var/lib/dpkg/status"), "w").close()
            repo = os.path.join(d, "repo")
            os.makedirs(os.path.join(repo, "dists/resolute/main/binary-amd64"), exist_ok=True)
            pkgs_text = "".join(
                f"Package: {p}\nVersion: 99.0\nArchitecture: amd64\n"
                f"Filename: pool/{p}.deb\nSize: 10\nDescription: synthetic test package\n\n"
                for p in ("bash", "sudo", "libc6", "nfua-settings", "python3-nfua-common",
                          "python3-nfua-demo", "linux-gamecapture")
            )
            pkg_bytes = pkgs_text.encode("utf-8")
            with open(os.path.join(repo, "dists/resolute/main/binary-amd64/Packages"), "wb") as f:
                f.write(pkg_bytes)
            with open(os.path.join(repo, "dists/resolute/Release"), "w", encoding="utf-8") as f:
                f.write(
                    "Origin: NFUA OS\nLabel: NFUA OS\nSuite: resolute\nCodename: resolute\n"
                    "Date: Mon, 30 Nov 2026 23:36:05 UTC\nArchitectures: amd64\nComponents: main\n"
                    f"MD5Sum:\n {hashlib.md5(pkg_bytes).hexdigest()} {len(pkg_bytes):16d} main/binary-amd64/Packages\n"
                    f"SHA256:\n {hashlib.sha256(pkg_bytes).hexdigest()} {len(pkg_bytes):16d} main/binary-amd64/Packages\n"
                )
            with open(os.path.join(d, "etc/apt/sources.list"), "w", encoding="utf-8") as f:
                f.write(f"deb [trusted=yes] file://{repo} resolute main\n")
            shutil.copyfile(
                os.path.join(RELEASE, "usr/share/nfua-release/etc/apt/preferences.d/nfuaos-pin"),
                os.path.join(d, "etc/apt/preferences.d/nfuaos-pin"),
            )
            cmd_base = [
                "-o", f"Dir={d}",
                "-o", f"Dir::State::status={d}/var/lib/dpkg/status",
                "-o", "APT::Architecture=amd64",
                "-o", "APT::Architectures=amd64",
            ]
            subprocess.run(["apt-get"] + cmd_base + ["update"], check=True, capture_output=True, text=True)
            targets = ["bash", "sudo", "libc6", "nfua-settings", "python3-nfua-common",
                       "python3-nfua-demo", "linux-gamecapture"]
            pol = subprocess.run(["apt-cache"] + cmd_base + ["policy"] + targets,
                                 check=True, capture_output=True, text=True).stdout
            blocks = {}
            cur = None
            for line in pol.splitlines():
                if line and not line.startswith(" ") and line.endswith(":"):
                    cur = line[:-1]
                    blocks[cur] = []
                elif cur is not None:
                    blocks[cur].append(line)
            for pkg in ("bash", "sudo", "libc6"):
                txt = "\n".join(blocks[pkg])
                self.assertIn("Candidate: (none)", txt, (pkg, txt))
                self.assertRegex(txt, r"\b99\.0\s+-1\b", (pkg, txt))
            for pkg in ("nfua-settings", "python3-nfua-common", "python3-nfua-demo", "linux-gamecapture"):
                txt = "\n".join(blocks[pkg])
                self.assertIn("Candidate: 99.0", txt, (pkg, txt))
                self.assertRegex(txt, r"\b99\.0\s+500\b", (pkg, txt))

    def test_gate_apt_pin_rejects_missing_or_weak(self):
        with open(os.path.join(RELEASE, "usr/share/nfua-release/etc/apt/preferences.d/nfuaos-pin"),
                  encoding="utf-8") as f:
            good = f.read()
        self.assertEqual(gate.apt_pin_problems(good), [])
        for bad in (
            "",
            "Package: nfua-* python3-nfua-* python3-nfua-common linux-gamecapture\nPin: release o=NFUA OS\nPin-Priority: 500\n",
            "Package: *\nPin: release o=NFUA OS\nPin-Priority: 100\n\n"
            "Package: nfua-* python3-nfua-* python3-nfua-common linux-gamecapture\nPin: release o=NFUA OS\nPin-Priority: 500\n",
            'Package: *\nPin: release o="NFUA OS"\nPin-Priority: -1\n\n'
            'Package: nfua-* python3-nfua-* python3-nfua-common linux-gamecapture\nPin: release o="NFUA OS"\nPin-Priority: 500\n',
            "Package: *\nPin: release o=NFUA OS\nPin-Priority: -1\n\n"
            "Package: nfua-* python3-nfua-* python3-nfua-common\nPin: release o=NFUA OS\nPin-Priority: 500\n",
            "Package: *\nPin: release o=NFUA OS\nPin-Priority: -1\n\n"
            "Package: nfua-* python3-nfua-common linux-gamecapture\nPin: release o=NFUA OS\nPin-Priority: 500\n",
            "Package: *\nPin: release o=NFUA OS\nPin-Priority: -1\n\n"
            "Package: nfua-* python3-nfua-* python3-nfua-common linux-gamecapture bash\nPin: release o=NFUA OS\nPin-Priority: 500\n",
        ):
            self.assertTrue(gate.apt_pin_problems(bad), bad)

    def test_postinst_does_not_resurrect_admin_deleted_files(self):
        # Debian Policy §10.7.3: if $rec exists (previously deployed) and admin deleted $dst, upgrade keeps it deleted.
        self.install()
        self.assertIsNotNone(self.read("/etc/apt/preferences.d/nfuaos-pin"))
        os.remove(os.path.join(self.root, "etc/apt/preferences.d/nfuaos-pin"))
        self.script("preinst", "upgrade", "1.5")
        self.unpack()
        self.script("postinst", "configure", "1.5")
        self.assertIsNone(self.read("/etc/apt/preferences.d/nfuaos-pin"))

    def test_upgrade_is_idempotent(self):
        self.install()
        before = self.diversions()
        self.script("preinst", "upgrade", "1.1")
        self.unpack()
        self.script("postinst", "configure", "1.1")
        self.assertEqual(self.diversions(), before)
        self.assertEqual(gate.os_release(self.read("/usr/lib/os-release"))["NAME"], "NFUA OS")

    def test_root_permissions_repaired_on_install_and_upgrade(self):
        os.chmod(self.root, 0o775)
        self.install()
        self.assertEqual(os.stat(self.root).st_mode & 0o777, 0o755)
        os.chmod(self.root, 0o777)
        self.script("preinst", "upgrade", "1.1")
        self.unpack()
        self.script("postinst", "configure", "1.1")
        self.assertEqual(os.stat(self.root).st_mode & 0o777, 0o755)

    def test_an_own_timer_mask_or_unit_is_left_alone(self):
        self.put("/etc/systemd/system/motd-news.timer", "[Timer]\nOnCalendar=weekly\n")
        self.install()
        self.remove_files()
        self.script("postrm", "remove")
        self.assertEqual(self.read("/etc/systemd/system/motd-news.timer"), "[Timer]\nOnCalendar=weekly\n")

    def test_hook_checks_the_built_packages_are_installed(self):
        # hook 15 since M3: mmdebstrap installs the packages from build/repo through the lists; the hook
        # checks every package of the repo is in the image at exactly the built version
        import json
        import shutil
        import subprocess
        import tempfile
        from nfua_iso import localrepo
        hook = os.path.join(paths.CONFIG, "hooks", "15-nfua-debs.sh")
        root = tempfile.mkdtemp(prefix="mmdebstrap.nfuatest-", dir=paths.sub("tmp"))
        tools = tempfile.mkdtemp(prefix="nfua-iso-hook15-", dir=paths.build_dir())
        rd = paths.sub("repo")
        had = os.path.isdir(rd)
        if had:
            self.skipTest("a repo folder exists in this build folder")
        try:
            os.makedirs(os.path.join(root, "etc"))
            os.makedirs(os.path.join(tools, "bin"))
            with open(os.path.join(tools, "bin", "chroot"), "w") as f:
                f.write("#!/bin/sh\nshift\n[ \"$1\" = dpkg-query ] || exit 9\n"
                        "v=\"$NFUA_FAKE_VERSION\"\n"
                        "if [ \"$v\" = by-pkg ]; then case \" $* \" in *\" nfua-os-nvidia \"*) v=26.04~beta1.3 ;; *) v=26.04~beta1.3 ;; esac; fi\n"
                        "printf 'install ok installed %s' \"$v\"\n")
            os.chmod(os.path.join(tools, "bin", "chroot"), 0o755)
            env = {"PATH": os.path.join(tools, "bin") + ":/usr/bin:/bin", "LANG": "C", "NFUA_ISO_CONFIG": paths.CONFIG,
                   "NFUA_ISO_BUILD": paths.build_dir(), "NFUA_FAKE_VERSION": "26.04~beta1.3"}
            r = subprocess.run(["sh", hook, root], env=env, capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("the packages step did not run", r.stderr)
            have = localrepo.write([self.deb])
            self.assertEqual(have, {"nfua-release": "26.04~beta1.3"})
            r = subprocess.run(["sh", hook, root], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("1 NFUA package(s) installed at the built versions", r.stdout)
            r = subprocess.run(["sh", hook, root], env=dict(env, NFUA_FAKE_VERSION="0.9"), capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("nfua-release 26.04~beta1.3 is not installed", r.stderr)
            os.makedirs(os.path.join(tools, "debs"))
            nv_meta = debs.build("nfua-os-nvidia", os.path.join(tools, "debs"))
            self.assertEqual(debs.lint(nv_meta), [])
            have = localrepo.write([self.deb, nv_meta])
            self.assertEqual(sorted(have), ["nfua-os-nvidia", "nfua-release"])
            r = subprocess.run(["sh", hook, root], env=dict(env, NFUA_ISO_VARIANT="standard", NFUA_FAKE_VERSION="by-pkg"),
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("1 NFUA package(s) installed at the built versions", r.stdout)
            r = subprocess.run(["sh", hook, root], env=dict(env, NFUA_ISO_VARIANT="nvidia", NFUA_FAKE_VERSION="by-pkg"),
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("2 NFUA package(s) installed at the built versions", r.stdout)
            r = subprocess_run_outside(hook)
            self.assertIn("refusing chroot path", r.stderr)
        finally:
            for d in (root, tools, rd):
                if os.path.realpath(d).startswith(paths.build_dir() + os.sep):
                    shutil.rmtree(d, ignore_errors=True)

    def test_local_repo_leaves_the_sources_first(self):
        import shutil
        import subprocess
        import tempfile
        hook = os.path.join(paths.CONFIG, "hooks", "05-local-repo.sh")
        hooks = sorted(f for f in os.listdir(os.path.join(paths.CONFIG, "hooks")) if f.endswith(".sh"))
        self.assertEqual(hooks[:2], ["02-restore-initramfs.sh", "05-local-repo.sh"])  # before any hook runs apt-get update
        root = tempfile.mkdtemp(prefix="mmdebstrap.nfuatest-", dir=paths.sub("tmp"))
        try:
            os.makedirs(os.path.join(root, "etc/apt/sources.list.d"))
            os.makedirs(os.path.join(root, "var/lib/apt/lists"))
            archive = "deb [signed-by=/k.gpg] https://snapshot.example.invalid/ubuntu resolute main\n"
            _write(os.path.join(root, "etc/apt/sources.list"),
                   archive + "deb [trusted=yes] copy:///build/folder/repo ./\n")
            _write(os.path.join(root, "var/lib/apt/lists/_build_folder_repo_._Packages"), "Package: x\n")
            _write(os.path.join(root, "var/lib/apt/lists/snapshot_dists_resolute_InRelease"), "x\n")
            env = {"PATH": "/usr/bin:/bin", "NFUA_ISO_CONFIG": paths.CONFIG, "NFUA_ISO_BUILD": paths.build_dir()}
            r = subprocess.run(["sh", hook, root], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(root, "etc/apt/sources.list")) as f:
                self.assertEqual(f.read(), archive)
            self.assertEqual(os.listdir(os.path.join(root, "var/lib/apt/lists")), ["snapshot_dists_resolute_InRelease"])
            r = subprocess_run_outside(hook)
            self.assertIn("refusing chroot path", r.stderr)
        finally:
            if os.path.realpath(root).startswith(paths.build_dir() + os.sep):
                shutil.rmtree(root, ignore_errors=True)

    def test_hook_order_and_pipeline(self):
        hooks = [os.path.basename(h) for h in sorted(os.listdir(os.path.join(paths.CONFIG, "hooks"))) if h.endswith(".sh")]
        self.assertLess(hooks.index("02-restore-initramfs.sh"), hooks.index("05-local-repo.sh"))
        self.assertLess(hooks.index("02-restore-initramfs.sh"), hooks.index("50-live.sh"))
        self.assertLess(hooks.index("10-files.sh"), hooks.index("15-nfua-debs.sh"))
        self.assertLess(hooks.index("15-nfua-debs.sh"), hooks.index("75-live-lists.sh"))
        with open(os.path.join(REPO, "nfua_iso", "image.py")) as f:
            text = f.read()
        self.assertLess(text.index("debs.build_all()"), text.index("mmdeb.run("))
        self.assertLess(text.index("localrepo.write("), text.index("mmdeb.run("))
        self.assertIn("extra_sources=[localrepo.source_line()]", text)
        self.assertNotIn("nfua-release", config.package_list("live-only"))
        self.assertIn("nfua-release", config.package_list("nfua-os-desktop", folder="meta"))

    def test_hook_02_restores_initramfs_diversion(self):
        import json
        import shutil
        import subprocess
        import tempfile
        hook = os.path.join(paths.CONFIG, "hooks", "02-restore-initramfs.sh")
        os.makedirs(paths.sub("tmp"), exist_ok=True)
        root = tempfile.mkdtemp(prefix="mmdebstrap.nfuatest-", dir=paths.sub("tmp"))
        tools = tempfile.mkdtemp(prefix="nfua-iso-hook02-", dir=paths.build_dir())
        fake_chroot = r"""#!/usr/bin/python3 -I
import json, os, sys
root, argv = sys.argv[1], sys.argv[2:]
st_file = os.environ["NFUA_STANDIN"] + ".state.json"
st = json.load(open(st_file))
with open(os.environ["NFUA_STANDIN"] + ".chroot", "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
if argv == ["dpkg-divert", "--list", "/usr/sbin/update-initramfs"]:
    if st.get("diverted"):
        print("local diversion of /usr/sbin/update-initramfs to /usr/sbin/update-initramfs.distrib")
elif argv == ["dpkg-divert", "--local", "--rename", "--remove", "/usr/sbin/update-initramfs"]:
    distrib = os.path.join(root, "usr/sbin/update-initramfs.distrib")
    real = os.path.join(root, "usr/sbin/update-initramfs")
    if os.path.exists(distrib):
        os.replace(distrib, real)
    if not st.get("keep_diverted"):
        st["diverted"] = False
    json.dump(st, open(st_file, "w"))
"""
        try:
            os.makedirs(os.path.join(root, "etc"))
            os.makedirs(os.path.join(root, "usr/sbin"))
            _write(os.path.join(root, "usr/sbin/update-initramfs"), "#!/bin/sh\nexit 0\n")
            os.chmod(os.path.join(root, "usr/sbin/update-initramfs"), 0o755)
            _write(os.path.join(root, "usr/sbin/update-initramfs.distrib"), "#!/bin/sh\necho real\n")
            os.chmod(os.path.join(root, "usr/sbin/update-initramfs.distrib"), 0o755)
            bindir = os.path.join(tools, "bin")
            os.makedirs(bindir)
            standin = os.path.join(tools, "standin")
            _write(standin + ".state.json", json.dumps({"diverted": True}))
            _write(os.path.join(bindir, "chroot"), fake_chroot)
            os.chmod(os.path.join(bindir, "chroot"), 0o755)
            env = {"PATH": bindir + ":/usr/bin:/bin", "LANG": "C", "NFUA_STANDIN": standin,
                   "NFUA_ISO_CONFIG": paths.CONFIG, "NFUA_ISO_BUILD": paths.build_dir()}
            r = subprocess.run(["sh", hook, root], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertFalse(os.path.exists(os.path.join(root, "usr/sbin/update-initramfs.distrib")))
            with open(os.path.join(root, "usr/sbin/update-initramfs")) as f:
                self.assertIn("echo real", f.read())
            with open(standin + ".chroot") as f:
                calls = [json.loads(line) for line in f]
            self.assertIn([root, "dpkg-divert", "--local", "--rename", "--remove", "/usr/sbin/update-initramfs"], calls)
            # Idempotent when diversion already removed
            r2 = subprocess.run(["sh", hook, root], env=env, capture_output=True, text=True)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            # Fails if real update-initramfs is missing after removal
            os.unlink(os.path.join(root, "usr/sbin/update-initramfs"))
            r3 = subprocess.run(["sh", hook, root], env=env, capture_output=True, text=True)
            self.assertNotEqual(r3.returncode, 0)
            # Fails if guarded outside mmdebstrap.*
            self.assertIn("refusing chroot path", subprocess_run_outside(hook).stderr)
        finally:
            for d in (root, tools):
                if os.path.realpath(d).startswith(paths.build_dir() + os.sep):
                    shutil.rmtree(d, ignore_errors=True)

    def test_hook_50_live_builds_initramfs_per_kernel(self):
        import json
        import shutil
        import subprocess
        import tempfile
        hook = os.path.join(paths.CONFIG, "hooks", "50-live.sh")
        os.makedirs(paths.sub("tmp"), exist_ok=True)
        root = tempfile.mkdtemp(prefix="mmdebstrap.nfuatest-", dir=paths.sub("tmp"))
        tools = tempfile.mkdtemp(prefix="nfua-iso-hook50-", dir=paths.build_dir())
        fake_chroot = r"""#!/usr/bin/python3 -I
import json, os, sys
root, argv = sys.argv[1], sys.argv[2:]
with open(os.environ["NFUA_STANDIN"] + ".chroot", "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
if argv[0] == "update-initramfs":
    k = argv[argv.index("-k") + 1]
    with open(os.path.join(root, "boot", "initrd.img-" + k), "w") as f:
        f.write("initrd-" + k + "\n")
"""
        try:
            os.makedirs(os.path.join(root, "etc"))
            os.makedirs(os.path.join(root, "boot"))
            _write(os.path.join(root, "boot/vmlinuz-6.14.0-1-generic"), "k1")
            _write(os.path.join(root, "boot/initrd.img-6.14.0-1-generic"), "old")
            _write(os.path.join(root, "boot/vmlinuz-6.14.0-2-generic"), "k2")
            bindir = os.path.join(tools, "bin")
            os.makedirs(bindir)
            standin = os.path.join(tools, "standin")
            _write(os.path.join(bindir, "chroot"), fake_chroot)
            os.chmod(os.path.join(bindir, "chroot"), 0o755)
            env = {"PATH": bindir + ":/usr/bin:/bin", "LANG": "C", "NFUA_STANDIN": standin,
                   "NFUA_ISO_CONFIG": paths.CONFIG, "NFUA_ISO_BUILD": paths.build_dir()}
            r = subprocess.run(["sh", hook, root], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(root, "etc/casper.conf")) as f:
                self.assertIn('export USERNAME="nfua"', f.read())
            with open(standin + ".chroot") as f:
                calls = [json.loads(line) for line in f]
            self.assertEqual(calls, [
                [root, "update-initramfs", "-u", "-k", "6.14.0-1-generic"],
                [root, "update-initramfs", "-c", "-k", "6.14.0-2-generic"],
            ])
            self.assertTrue(os.path.isfile(os.path.join(root, "boot/initrd.img-6.14.0-2-generic")))
            # Fails when no kernel is installed
            for f in ("boot/vmlinuz-6.14.0-1-generic", "boot/vmlinuz-6.14.0-2-generic"):
                os.unlink(os.path.join(root, f))
            r_none = subprocess.run(["sh", hook, root], env=env, capture_output=True, text=True)
            self.assertNotEqual(r_none.returncode, 0)
            self.assertIn("no kernel found", r_none.stderr)
            self.assertIn("refusing chroot path", subprocess_run_outside(hook).stderr)
        finally:
            for d in (root, tools):
                if os.path.realpath(d).startswith(paths.build_dir() + os.sep):
                    shutil.rmtree(d, ignore_errors=True)


# ---- M3 wave 0c: the package pipeline (stand-in repos, a stand-in builder tree) ---------------------

K2_GOOD = """[package]
name = "nfua-demo"
summary = "Demo app"
description = \"\"\"A demo app for the pipeline tests.

Second paragraph.\"\"\"
section = "x11"
depends = ["python3-gi", "python3-pyqt6 (>= 6.4) | python3-pyqt5"]
recommends = ["nfua-explorer"]
version = "auto"
main = "run.py"

[[hotkey]]
key = "<Super>d"
command = "nfua-demo --toggle"
"""


def _standin_tree(case):
    """A builder tree whose /usr is the host's, bound read-only (python3 + the standard library,
    binutils): stand-in for build/builder/tree in the fast suite."""
    if not _userns_ok():
        case.skipTest("unprivileged user namespaces are not available here")
    t = paths.sub("standin-tree")
    if not os.path.isdir(t):
        for d in ("proc", "dev", "tmp", "etc", "home", "usr"):
            os.makedirs(os.path.join(t, d), exist_ok=True)
        for n in ("bin", "sbin", "lib", "lib64"):
            if os.path.islink("/" + n):
                os.symlink(os.readlink("/" + n), os.path.join(t, n))
    return t, [("/usr", "/usr", "ro")]


def _userns_ok():
    import subprocess
    try:
        return subprocess.run(["unshare", "--user", "--map-root-user", "true"], capture_output=True).returncode == 0
    except OSError:
        return False


def _git_repo(apps, name, files, modes=None):
    """A stand-in repo NAME under APPS with FILES {rel: text}; returns its commit id."""
    import subprocess
    repo = os.path.join(apps, name)
    for rel, text in files.items():
        p = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(text if isinstance(text, bytes) else text.encode())
        if (modes or {}).get(rel):
            os.chmod(p, modes[rel])
    env = {"PATH": "/usr/bin:/bin", "HOME": repo, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid", "GIT_COMMITTER_NAME": "Test",
           "GIT_COMMITTER_EMAIL": "test@example.invalid", "GIT_COMMITTER_DATE": "2026-11-27T15:30:12Z",
           "GIT_AUTHOR_DATE": "2026-11-27T15:30:12Z"}
    for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "one"]):
        subprocess.run(["git", "-C", repo] + args, env=env, check=True, capture_output=True)
    return subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], env=env, check=True, capture_output=True,
                          text=True).stdout.strip()


UNLICENSE = "This is free and unencumbered software released into the public domain.\n\n" \
            "For more information, please refer to <https://unlicense.org/>\n"

# a K1 installer: stages a run script, a wrapper, a menu entry, a session login entry and an /etc file
K1_INSTALL = r"""import json, os, sys
argv = sys.argv[1:]
dest = argv[argv.index("--destdir") + 1]
mode = os.environ.get("DEMO_MODE", "") or open(os.path.join(os.path.dirname(__file__), "mode")).read().strip()
def put(rel, text, x=False):
    p = os.path.join(dest, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)
    os.chmod(p, 0o755 if x else 0o644)
import helper                                     # a sibling module: needs the script's folder on sys.path
put("usr/lib/nfua/nfua-demo/run.py", "print(%r)\n" % helper.WORD)
put("usr/bin/nfua-demo", "#!/bin/sh\nexec /usr/bin/python3 /usr/lib/nfua/nfua-demo/run.py \"$@\"\n", True)
put("usr/share/applications/nfua-demo.desktop", "[Desktop Entry]\nType=Application\nName=Demo\nExec=nfua-demo\n")
put("etc/xdg/xdg-nfua/autostart/nfua-demo.desktop",
    "[Desktop Entry]\nType=Application\nName=Demo\nExec=nfua-demo --start\nOnlyShowIn=XFCE;\nNoDisplay=true\n")
put("etc/xdg/nfua/demo/defaults.conf", "a=1\n")
if "--hotkeys" in argv:
    table = json.load(open(argv[argv.index("--hotkeys") + 1]))
    keys = [h["key"] for h in table]
    if len(keys) != len(set(keys)):
        print("duplicate key", file=sys.stderr)
        sys.exit(2)
    put("etc/xdg/xdg-nfua/hotkeys.json", json.dumps(table, sort_keys=True))
if mode == "home":
    open(os.path.join(os.environ["HOME"], ".demo"), "w").write("x")
if mode == "var":
    put("var/lib/nfua-demo/state", "x")
if mode == "fail":
    sys.exit(3)
if mode == "elf":                                 # a real x86-64 program (the pipeline strips it)
    import shutil
    shutil.copyfile("/usr/bin/true", os.path.join(dest, "usr/lib/nfua/nfua-demo/helper.bin"))
if mode == "net":
    import socket
    try:
        socket.create_connection(("192.0.2.1", 80), timeout=2)
        put("usr/lib/nfua/nfua-demo/NET", "reached")
    except OSError:
        put("usr/lib/nfua/nfua-demo/NONET", "no network")
"""


class Packaging(unittest.TestCase):
    """Wave 0c: the K2 reader, the stage steps (copy; K1 install inside a stand-in builder tree made of
    the host's /usr, read-only), control / md5sums / conffiles / copyright / changelog, Q10 scripts,
    the lint rules, the local repo, the K3 hotkey call, reproducible packages."""

    @classmethod
    def setUpClass(cls):
        import tempfile
        cls.apps = tempfile.mkdtemp(prefix="nfua-iso-apps-", dir=paths.build_dir())
        cls.old = os.environ.get("NFUA_ISO_APPS")
        os.environ["NFUA_ISO_APPS"] = cls.apps

    @classmethod
    def tearDownClass(cls):
        import shutil
        if cls.old is None:
            os.environ.pop("NFUA_ISO_APPS", None)
        else:
            os.environ["NFUA_ISO_APPS"] = cls.old
        if cls.apps.startswith(paths.build_dir() + os.sep):
            shutil.rmtree(cls.apps, ignore_errors=True)
        shutil.rmtree(paths.sub("standin-tree"), ignore_errors=True)

    # -- K2 ----------------------------------------------------------------------------------
    def test_k2_reader_defaults_and_folding(self):
        from nfua_iso import pkgtoml
        cfg = pkgtoml.parse(K2_GOOD)
        self.assertEqual(cfg["name"], "nfua-demo")
        self.assertEqual(cfg["architecture"], "all")
        self.assertEqual(cfg["section"], "x11")
        self.assertEqual(cfg["depends"], ["python3-gi", "python3-pyqt6 (>= 6.4) | python3-pyqt5"])
        self.assertEqual(cfg["suggests"], [])
        self.assertEqual(cfg["enhances"], [])
        self.assertEqual(cfg["main"], "run.py")
        cfg_enh = pkgtoml.parse(K2_GOOD.replace('recommends = ["nfua-explorer"]',
                                                'recommends = ["nfua-explorer"]\nenhances = ["obs-studio"]'))
        self.assertEqual(cfg_enh["enhances"], ["obs-studio"])
        with self.assertRaises(pkgtoml.PackageTomlError):
            pkgtoml.parse(K2_GOOD.replace('recommends = ["nfua-explorer"]',
                                          'recommends = ["nfua-explorer"]\nenhances = ["a | b"]'))
        with self.assertRaises(pkgtoml.PackageTomlError):
            pkgtoml.parse(K2_GOOD.replace('recommends = ["nfua-explorer"]',
                                          'recommends = ["nfua-explorer"]\nenhances = ["obs-studio", "obs-studio"]'))
        self.assertEqual(cfg["description"], " A demo app for the pipeline tests.\n .\n Second paragraph.")
        self.assertEqual(cfg["hotkeys"], [{"package": "nfua-demo", "key": "<Super>d", "command": "nfua-demo --toggle",
                                           "startup_notify": False}])
        minimal = pkgtoml.parse('[package]\nname = "nfua-x"\nsummary = "X"\ndescription = "Y."\n')
        self.assertEqual((minimal["section"], minimal["architecture"], minimal["version"], minimal["main"]),
                         ("misc", "all", "auto", None))
        long = pkgtoml.fold(" ".join(["word"] * 60))
        self.assertTrue(all(len(l) <= 79 and l.startswith(" ") for l in long.splitlines()))

    def test_k2_reader_is_strict(self):
        from nfua_iso import pkgtoml
        bad = [
            (K2_GOOD + "\n[extra]\nx = 1\n", "unknown key"),
            (K2_GOOD.replace('section = "x11"', 'section = "x11"\npriority = "optional"'), "unknown key(s) in [package]"),
            (K2_GOOD.replace('command = "nfua-demo --toggle"', 'command = "nfua-demo"\nwhen = "login"'), "in hotkey 1"),
            (K2_GOOD.replace('name = "nfua-demo"', 'name = "NFUA_Demo"'), "Debian package name"),
            (K2_GOOD.replace('summary = "Demo app"', 'summary = ""'), "summary"),
            (K2_GOOD.replace('summary = "Demo app"', 'summary = "%s"' % ("x" * 81)), "longer than 80"),
            (K2_GOOD.replace('section = "x11"', 'section = "toys"'), "Debian section"),
            (K2_GOOD.replace('section = "x11"', 'section = "x11"\narchitecture = "arm64"'), "architecture"),
            (K2_GOOD.replace('"python3-gi"', '"python3-gi >= 3"'), "not a package relation"),
            (K2_GOOD.replace('recommends = ["nfua-explorer"]', 'recommends = "nfua-explorer"'), "list of strings"),
            (K2_GOOD.replace('version = "auto"', 'version = "v1"'), "version must be"),
            (K2_GOOD.replace('main = "run.py"', 'main = "../run.py"'), "main must be"),
            (K2_GOOD.replace('key = "<Super>d"', 'key = "Super+d"'), "accelerator"),
            (K2_GOOD.replace('command = "nfua-demo --toggle"', 'command = "nfua-demo"\nstartup_notify = "no"'), "true or false"),
            (K2_GOOD + '\n[[hotkey]]\nkey = "<Super>d"\ncommand = "other"\n', "listed twice"),
            ("[package\n", "not valid TOML"),
        ]
        for text, why in bad:
            with self.assertRaises(pkgtoml.PackageTomlError, msg=why) as e:
                pkgtoml.parse(text)
            self.assertIn(why, str(e.exception))
        with self.assertRaises(pkgtoml.PackageTomlError) as e:
            pkgtoml.parse(K2_GOOD, brand_check=lambda t: ["demo"] if "demo" in t else [])
        self.assertIn("brand term", str(e.exception))

    def test_version_auto(self):
        import tempfile
        from nfua_iso import pkgtoml
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as src:
            self.assertEqual(pkgtoml.base_version(src, "nfua-x"), "0")
            with self.assertRaises(pkgtoml.PackageTomlError):
                pkgtoml.base_version(src, "nfua-x", "auto", "run.py")                  # main missing
            with open(os.path.join(src, "run.py"), "w") as f:
                f.write("import os\n__version__ = \"1.4.2\"\n")
            self.assertEqual(pkgtoml.base_version(src, "nfua-x", "auto", "run.py"), "1.4.2")
            self.assertEqual(pkgtoml.base_version(src, "nfua-x"), "0")                  # no main: not searched
            self.assertEqual(pkgtoml.base_version(src, "nfua-x", "2.0"), "2.0")
            with open(os.path.join(src, "VERSION"), "w") as f:
                f.write("3.1\n")
            self.assertEqual(pkgtoml.base_version(src, "nfua-x", "auto", "run.py"), "3.1")   # VERSION first
        from nfua_iso import packages
        when = 1795793412                                           # 2026-11-27 15:30:12 UTC
        self.assertEqual(packages.full_version("0.2.41", when, "0569353a0b71" + "0" * 28),
                         "0.2.41+20261127.153012.g0569353")

    def test_fragments(self):
        import tempfile
        from nfua_iso import pkgtoml
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            open(os.path.join(d, "package.toml"), "w").write(K2_GOOD)
            _write(os.path.join(d, "postinst"), 'case "$1" in configure) : ;; esac\n')
            self.assertEqual(set(pkgtoml.fragments(d)), {"postinst"})
            for name, text, why in (("prerm", "#!/bin/sh\n:\n", "no #! line"), ("postrm", "if then\n", "postrm"),
                                    ("config", ":\n", "unknown file")):
                _write(os.path.join(d, name), text)
                with self.assertRaises(pkgtoml.PackageTomlError) as e:
                    pkgtoml.fragments(d)
                self.assertIn(why, str(e.exception))
                os.remove(os.path.join(d, name))
            _write(os.path.join(d, "copyright"), "Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/\n")
            self.assertEqual(set(pkgtoml.fragments(d)), {"postinst"})
            _write(os.path.join(d, "copyright"), "not dep5\n")
            with self.assertRaises(pkgtoml.PackageTomlError):
                pkgtoml.fragments(d)

    # -- staging + packaging ------------------------------------------------------------------
    def standin_tree(self):
        return _standin_tree(self)

    def demo_repo(self, name="nfua-demo", mode="", toml=K2_GOOD, extra=None):
        files = {"LICENSE": UNLICENSE, "install.py": K1_INSTALL, "helper.py": "WORD = 'demo'\n", "mode": mode + "\n",
                 "run.py": "__version__ = \"1.2\"\n", "packaging/package.toml": toml,
                 "packaging/postinst": 'case "$1" in configure) echo demo-configured ;; esac\n',
                 "tests/test_x.py": "x = 1\n", "README.md": "# demo\n"}
        files.update(extra or {})
        import shutil
        shutil.rmtree(os.path.join(self.apps, name), ignore_errors=True)
        commit = _git_repo(self.apps, name, files)
        return {"name": name, "package": name, "commit": commit, "stage": "install", "dest": "", "subdir": "",
                "parts": [], "exclude": ["tests"], "needs": {}, "session": False}

    def build(self, repos):
        from nfua_iso import packages
        tree, binds = self.standin_tree()
        for r in repos:
            sources.export(r)
        out = paths.folder("pkgs-test")
        for n in os.listdir(out):
            os.remove(os.path.join(out, n))
        return packages.build_all(None, repos, out, tree=tree, extra_binds=binds)

    def test_k1_stage_and_package(self):
        import subprocess
        r = self.demo_repo()
        (_r, cfg, deb), = self.build([r])
        self.assertEqual(os.path.basename(deb), "nfua-demo_1.2+20261127.153012.g%s_all.deb" % r["commit"][:7])
        self.assertEqual(debs.lint(deb), [])
        f = debs.control(subprocess.run(["dpkg-deb", "-f", deb], capture_output=True, text=True).stdout)
        self.assertEqual(f["Depends"], "python3, python3-gi, python3-pyqt6 (>= 6.4) | python3-pyqt5")
        self.assertEqual(f["Recommends"], "nfua-explorer")
        self.assertEqual(f["Maintainer"], "NFUA OS <hinoobfromua@gmail.com>")
        self.assertEqual((f["Section"], f["Priority"], f["Architecture"]), ("x11", "optional", "all"))
        names = [m.name for m, _d in debs.data_members(deb)]
        self.assertIn("./usr/lib/nfua/nfua-demo/run.py", names)
        self.assertIn("./usr/share/doc/nfua-demo/copyright", names)
        self.assertIn("./usr/share/doc/nfua-demo/changelog.gz", names)
        self.assertFalse([n for n in names if "tests" in n or n.endswith(".md") or "__pycache__" in n])
        ctl = paths.sub("ctl-test")
        import shutil
        shutil.rmtree(ctl, ignore_errors=True)
        subprocess.run(["dpkg-deb", "-e", deb, ctl], check=True)
        with open(os.path.join(ctl, "conffiles")) as fh:
            self.assertEqual(fh.read().split(), ["/etc/xdg/nfua/demo/defaults.conf",
                                                 "/etc/xdg/xdg-nfua/autostart/nfua-demo.desktop"])
        with open(os.path.join(ctl, "postinst")) as fh:
            post = fh.read()
        self.assertTrue(post.startswith("#!/bin/sh\nset -e\n"))
        self.assertIn("/usr/bin/python3 -I -m compileall -q", post)              # Q10
        self.assertIn("${DPKG_ROOT:-}$d", post)
        self.assertIn("'/usr/lib/nfua/nfua-demo'", post)
        self.assertLess(post.index("compileall"), post.index("echo demo-configured"))   # ours before the fragment
        with open(os.path.join(ctl, "prerm")) as fh:
            prerm_txt = fh.read()
        self.assertIn("-name __pycache__", prerm_txt)
        self.assertIn("${DPKG_ROOT:-}$d", prerm_txt)
        for n in ("postinst", "prerm"):
            self.assertEqual(subprocess.run(["sh", "-n", os.path.join(ctl, n)]).returncode, 0)
        with open(os.path.join(ctl, "md5sums")) as fh:
            for line in fh:
                md5, rel = line.split(None, 1)
                m = [d for mm, d in debs.data_members(deb) if mm.name == "./" + rel.strip()][0]
                self.assertEqual(hashlib_md5(m), md5)
        cr = [d for mm, d in debs.data_members(deb) if mm.name.endswith("doc/nfua-demo/copyright")][0]
        self.assertTrue(cr.startswith(debs.DEP5.encode()))
        self.assertIn(b"License: Unlicense", cr)
        # reproducible: the same commit gives the same bytes
        with open(deb, "rb") as fh:
            first = fh.read()
        (_r, _c, deb2), = self.build([r])
        with open(deb2, "rb") as fh:
            self.assertEqual(fh.read(), first)
        shutil.rmtree(ctl, ignore_errors=True)

    def test_enhances_and_scroll_dl_and_builder_packages(self):
        import subprocess
        from nfua_iso import builder, lintian, localrepo, packages
        for p in ("libobs-dev", "libvulkan-dev", "libegl-dev", "libxcb-xfixes0-dev",
                  "libpixman-1-dev", "libpciaccess-dev", "file", "python3-cryptography"):
            self.assertIn(p, builder.PACKAGES)
        self.assertIn(("diversion-for-unknown-file", "nfua-scroll"), lintian.allow_rules())
        self.assertIn(("sharedobject-in-library-directory-missing-soname", "linux-gamecapture"), lintian.allow_rules())
        self.assertTrue(packages.own("linux-gamecapture"))
        self.assertFalse(packages.own("evil-pkg"))

        # M-139: Enhances: emitted in DEBIAN/control and localrepo Packages index in standard stanza order
        toml = K2_GOOD.replace('recommends = ["nfua-explorer"]',
                               'recommends = ["nfua-explorer"]\nsuggests = ["obs-studio"]\nenhances = ["obs-studio"]\nconflicts = ["other"]')
        r_enh = self.demo_repo(toml=toml)
        (_r, _c, deb), = self.build([r_enh])
        self.assertEqual(debs.lint(deb), [])
        raw_ctl = subprocess.run(["dpkg-deb", "-f", deb], capture_output=True, text=True, check=True).stdout
        ctl = debs.control(raw_ctl)
        self.assertEqual(ctl["Enhances"], "obs-studio")
        self.assertLess(raw_ctl.index("Suggests:"), raw_ctl.index("Enhances:"))
        self.assertLess(raw_ctl.index("Enhances:"), raw_ctl.index("Conflicts:"))
        self.assertLess(localrepo.FIRST.index("Suggests"), localrepo.FIRST.index("Enhances"))
        self.assertLess(localrepo.FIRST.index("Enhances"), localrepo.FIRST.index("Conflicts"))

        # nfua-scroll: driver/dl/ (gitignored host .deb cache) bound read-only to /dl + NFUA_SCROLL_DL=/dl
        scroll_install = r"""import os, sys
argv = sys.argv[1:]
dest = argv[argv.index("--destdir") + 1]
dl = os.environ.get("NFUA_SCROLL_DL", "")
if dl != "/dl":
    sys.exit("bad NFUA_SCROLL_DL: %r" % (dl,))
cached = open(os.path.join(dl, "cached.deb"), "rb").read()
try:
    open(os.path.join(dl, "write-test"), "w").write("no")
    sys.exit("dl bind was writable!")
except OSError:
    pass
out = os.path.join(dest, "usr/lib/nfua/nfua-scroll/cached.len")
os.makedirs(os.path.dirname(out), exist_ok=True)
open(out, "w").write(str(len(cached)))
"""
        r_scroll = self.demo_repo("nfua-scroll",
                                  toml=K2_GOOD.replace('name = "nfua-demo"', 'name = "nfua-scroll"')
                                  .replace('main = "run.py"\n', ''),
                                  extra={"install.py": scroll_install,
                                         "driver/dl/SOURCES.sha256": "deadbeef  dl/cached.deb\n"})
        # Simulate gitignored .deb in repo's driver/dl/ (NOT committed to git, so absent from git archive!)
        with open(os.path.join(self.apps, "nfua-scroll", "driver", "dl", "cached.deb"), "wb") as f:
            f.write(b"FAKE-DEB-PAYLOAD")
        (_rs, _cs, deb_s), = self.build([r_scroll])
        self.assertEqual(debs.lint(deb_s), [])
        staged_payload = [d for mm, d in debs.data_members(deb_s) if mm.name == "./usr/lib/nfua/nfua-scroll/cached.len"][0]
        self.assertEqual(staged_payload, b"16")

    def test_k1_rules_are_enforced(self):
        from nfua_iso import builder
        for mode, err in (("home", "wrote into HOME"), ("var", "outside usr/ and etc/"), ("fail", "exit 3")):
            r = self.demo_repo(mode=mode)
            with self.assertRaises(runner.BuildError, msg=mode) as e:
                self.build([r])
            self.assertIn(err, str(e.exception), mode)
        r = self.demo_repo(mode="net")
        self.build([r])
        self.assertTrue(os.path.exists(paths.sub("stage", "nfua-demo", "usr/lib/nfua/nfua-demo/NONET")))
        r = self.demo_repo(mode="elf")
        (_r, _c, deb), = self.build([r])
        self.assertIn("ELF files in an Architecture: all package", " ".join(debs.lint(deb)))
        r = self.demo_repo(mode="elf", toml=K2_GOOD.replace('section = "x11"', 'section = "x11"\narchitecture = "amd64"'))
        (_r, _c, deb), = self.build([r])
        self.assertEqual(debs.lint(deb), [])
        # the staging command: -E -s -B (not -I: the script's folder stays on sys.path), no network,
        # the pinned library in its installed place and named by NFUA_COMMON
        cmd = builder.stage_command(paths.sub("standin-tree"), paths.sub("src"), paths.sub("stage", "x"),
                                    paths.sub("home-x"), library=paths.sub("lib-x"))
        self.assertIn("--net", cmd)
        i = cmd.index("python3")
        self.assertEqual(cmd[i:i + 4], ["python3", "-E", "-s", "-B"])
        self.assertIn("NFUA_COMMON=/usr/lib/python3/dist-packages", cmd)
        self.assertIn("/usr/lib/python3/dist-packages/nfua_common", cmd)

    def test_session_gets_every_hotkey(self):
        import json
        a = self.demo_repo()
        sess_install = K1_INSTALL.replace("nfua-demo", "nfua-sess").replace("nfua/demo", "nfua/sess")
        b = self.demo_repo("nfua-sess", toml=K2_GOOD.replace('name = "nfua-demo"', 'name = "nfua-sess"')
                           .replace('key = "<Super>d"', 'key = "<Super>s"'),
                           extra={"install.py": sess_install})
        b["session"] = True
        built = self.build([b, a])
        self.assertEqual([c["name"] for _r, c, _d in built], ["nfua-demo", "nfua-sess"])        # the session last
        with open(paths.sub("stage", "nfua-sess", "etc/xdg/xdg-nfua/hotkeys.json")) as f:
            self.assertEqual(sorted(h["key"] for h in json.load(f)), ["<Super>d", "<Super>s"])
        b2 = self.demo_repo("nfua-sess", toml=K2_GOOD.replace('name = "nfua-demo"', 'name = "nfua-sess"'),
                            extra={"install.py": sess_install})
        b2["session"] = True
        with self.assertRaises(runner.BuildError) as e:                                     # both use <Super>d
            self.build([b2, a])
        self.assertIn("exit 2", str(e.exception))

    def test_copy_stage(self):
        from nfua_iso import packages
        files = {"LICENSE": UNLICENSE, "lib/x.py": "X = 1\n", "lib/README.md": "doc\n", "lib/tests/t.py": "t\n",
                 "lib/__init__.py": "__version__ = \"0.9\"\n", "README.md": "doc\n", "shots/a.txt": "s\n"}
        commit = _git_repo(self.apps, "nfua-lib", files)
        r = {"name": "nfua-lib", "package": "python3-nfua-lib", "commit": commit, "stage": "copy",
             "dest": "usr/lib/python3/dist-packages", "subdir": "", "parts": [], "exclude": [], "needs": {},
             "session": False}
        src = sources.export(r)
        out = packages.stage_copy(r, src, paths.sub("stage", "copytest"))
        self.assertEqual(packages.rel_files(out), ["usr/lib/python3/dist-packages/lib/__init__.py",
                                                   "usr/lib/python3/dist-packages/lib/x.py"])
        self.assertEqual(packages.code_roots(out), [])           # not a Q10 root: dist-packages/<other>
        lib = paths.sub("stage", "copytest2")
        os.makedirs(os.path.join(lib, "usr/lib/python3/dist-packages/nfua_common"), exist_ok=True)
        _write(os.path.join(lib, "usr/lib/python3/dist-packages/nfua_common/a.py"), "a = 1\n")
        self.assertEqual(packages.code_roots(lib), ["/usr/lib/python3/dist-packages/nfua_common"])
        with self.assertRaises(runner.BuildError):              # no K2 file and no pipeline copy
            packages.metadata(r, src)

    def test_lint_rules_each_trip(self):
        import tarfile
        def member(name, data=b"x\n", mode=0o644, kind=tarfile.REGTYPE, link=""):
            ti = tarfile.TarInfo("./" + name)
            ti.type, ti.mode, ti.linkname, ti.uname, ti.gname = kind, mode, link, "root", "root"
            ti.size = len(data or b"")
            return ti, (data if kind == tarfile.REGTYPE else None)
        dep5 = debs.DEP5.encode() + b"\n"
        base = [member("usr/share/doc/nfua-demo/copyright", dep5),
                member("usr/lib/nfua/nfua-demo/run.py", b"print(1)\n"),
                member("usr/bin/nfua-demo", b"#!/bin/sh\nexec /usr/bin/python3 /usr/lib/nfua/nfua-demo/run.py\n", 0o755)]
        self.assertEqual(debs.content_problems("nfua-demo", "all", base), [])
        elf = b"\x7fELF\x02\x01\x01" + b"\0" * 11
        cases = [
            ([member("usr/local/bin/x")], "never ships here"),
            ([member("usr/lib/nfua/nfua-demo/tests/t.py", b"x = 1\n")], "development leftover"),
            ([member("usr/lib/nfua/nfua-demo/.git/config")], "development leftover"),
            ([member("usr/lib/nfua/nfua-demo/README.md")], "repo document"),
            ([member("usr/lib/nfua/nfua-demo/__pycache__/run.cpython-314.pyc")], "byte code"),
            ([member("usr/lib/nfua/nfua-demo/bad.py", b"def (:\n")], "syntax error"),
            ([member("usr/lib/nfua/nfua-demo/h", elf + (62).to_bytes(2, "little") + b"\0" * 40)], "ELF files in an Architecture: all"),
            ([member("usr/lib/nfua/nfua-demo/h", elf + (183).to_bytes(2, "little") + b"\0" * 40)], "not x86-64"),
            ([member("usr/lib/nfua/nfua-demo/s", mode=0o4755)], "set-id"),
            ([member("usr/bin/nfua-other", b"#!/bin/sh\nexec /usr/bin/python3 /usr/lib/nfua/nfua-demo/gone.py\n", 0o755)],
             "which the package does not have"),
            ([member("usr/bin/nfua-link", None, kind=tarfile.SYMTYPE, link="/usr/lib/nfua/nfua-demo/run.py")], "not a link"),
            ([member("usr/lib/nfua/nfua-demo/l", None, kind=tarfile.SYMTYPE, link="/home/someone/x")], "link to"),
            ([member("usr/share/applications/nfua-demo.desktop", b"[Desktop Entry]\nName=D\n")], "needs Name and Type"),
            ([member("usr/share/applications/nfua-demo.desktop", b"[Desktop Entry]\nType=Application\nName=D\n")], "no Exec"),
            ([member("usr/share/applications/nfua-demo.desktop",
                     b"[Desktop Entry]\nType=Application\nName=D\nExec=/usr/lib/nfua/nfua-demo/gone\n")], "not in the package"),
            ([member("etc/xdg/autostart/nfua-demo.desktop", b"[Desktop Entry]\nType=Application\nName=D\nExec=nfua-demo\n")],
             "belongs in /etc/xdg/xdg-nfua/autostart"),
            ([member("etc/xdg/xdg-nfua/autostart/nfua-demo.desktop",
                     b"[Desktop Entry]\nType=Application\nName=D\nExec=nfua-demo\nOnlyShowIn=NFUA;\n")], "must name XFCE"),
            ([member("usr/share/dbus-1/system-services/io.github.nfuaos.Demo1.service",
                     b"[D-BUS Service]\nName=io.github.nfuaos.Demo1\nExec=/usr/bin/python3 -I /usr/libexec/nfua/nfua-demo-helper\nUser=root\n")],
             "does not have"),
            ([member("usr/libexec/nfua/nfua-demo-helper"),
              member("usr/share/dbus-1/system-services/io.github.nfuaos.Demo1.service",
                     b"[D-BUS Service]\nName=io.github.nfuaos.Demo1\nExec=/usr/bin/python3 -I /usr/libexec/nfua/nfua-demo-helper\nUser=root\n")],
             "no bus policy"),
            ([member("etc/dbus-1/system.d/io.github.nfuaos.Demo1.conf", b"<busconfig/>")], "go to /usr/share/dbus-1"),
            ([member("usr/share/polkit-1/actions/io.github.nfuaos.demo.policy", b"<policyconfig>")], "not well-formed XML"),
        ]
        for what, prefix in debs._leaked_dev_markers():
            cases.append(([member("usr/lib/nfua/nfua-demo/pathleak.py", ("DIR = %r\n" % (prefix + "x")).encode())],
                          "leaked " + what))
        for extra, want in cases:
            got = debs.content_problems("nfua-demo", "all", base + extra)
            self.assertTrue(any(want in g for g in got), (want, got))
        good_service = [member("usr/libexec/nfua/nfua-demo-helper"),
                        member("usr/share/dbus-1/system-services/io.github.nfuaos.Demo1.service",
                               b"[D-BUS Service]\nName=io.github.nfuaos.Demo1\nExec=/usr/bin/python3 -I /usr/libexec/nfua/nfua-demo-helper\nUser=root\n"),
                        member("usr/share/dbus-1/system.d/io.github.nfuaos.Demo1.conf",
                               b'<busconfig><policy user="root"><allow own="io.github.nfuaos.Demo1"/></policy></busconfig>')]
        self.assertEqual(debs.content_problems("nfua-demo", "all", base + good_service), [])
        hidden_override = [member("etc/xdg/xdg-nfua/autostart/other.desktop",
                                  b"[Desktop Entry]\nType=Application\nName=O\nHidden=true\nOnlyShowIn=XFCE;\n")]
        self.assertEqual(debs.content_problems("nfua-demo", "all", base + hidden_override), [])
        servicemenu = [member("usr/share/kio/servicemenus/nfua-demo.desktop",
                              b"[Desktop Entry]\nType=Service\nActions=a;\n[Desktop Action a]\nName=A\nExec=nfua-demo\n")]
        self.assertEqual(debs.content_problems("nfua-demo", "all", base + servicemenu), [])     # not a menu entry
        self.assertTrue(any("copyright" in g for g in debs.content_problems("nfua-demo", "all", base[1:])))
        live = [member("usr/share/doc/nfua-live/copyright", dep5),
                member("etc/xdg/autostart/nfua-live-session.desktop",
                       b"[Desktop Entry]\nType=Application\nName=L\nExec=/usr/libexec/nfua-live/session-start\n"),
                member("usr/libexec/nfua-live/session-start", b"#!/bin/sh\n", 0o755)]
        self.assertEqual(debs.content_problems("nfua-live", "all", live), [])        # live-only: purged at install

    # -- the local repo, meta package, gate A, lintian ---------------------------------------
    def test_local_repo_index(self):
        import hashlib
        from nfua_iso import localrepo
        out = paths.folder("debs-test")
        built = [debs.build(n, out) for n in ("nfua-release", "nfua-os-desktop")]
        have = localrepo.write(built, when=1795793412)
        self.assertEqual(sorted(have), ["nfua-os-desktop", "nfua-release"])
        idx = localrepo.read_index()
        self.assertEqual([x["Package"] for x in idx], ["nfua-os-desktop", "nfua-release"])
        for x in idx:
            p = os.path.join(localrepo.repo_dir(), x["Filename"][2:])
            with open(p, "rb") as f:
                data = f.read()
            self.assertEqual(int(x["Size"]), len(data))
            self.assertEqual(x["SHA256"], hashlib.sha256(data).hexdigest())
            self.assertTrue(x["Filename"].startswith("./"))
            self.assertTrue(x["Description"])
        with open(os.path.join(localrepo.repo_dir(), "Packages"), "rb") as f:
            index = f.read()
        with open(os.path.join(localrepo.repo_dir(), "Release")) as f:
            rel = f.read()
        self.assertIn(" %s %d Packages" % (hashlib.sha256(index).hexdigest(), len(index)), rel)
        self.assertIn("Date: Fri, 27 Nov 2026 15:30:12 UTC", rel)
        self.assertEqual(localrepo.source_line(), "deb [trusted=yes] copy://%s ./" % localrepo.repo_dir())
        localrepo.write(built, when=1795793412)
        with open(os.path.join(localrepo.repo_dir(), "Packages"), "rb") as f:
            self.assertEqual(f.read(), index)                                          # reproducible
        desk = [x for x in idx if x["Package"] == "nfua-os-desktop"][0]
        self.assertEqual(desk["Depends"].split(", "), config.package_list("nfua-os-desktop", folder="meta"))
        import shutil
        shutil.rmtree(localrepo.repo_dir(), ignore_errors=True)

    def test_meta_package_depends_resolve(self):
        from nfua_iso import packages
        known = packages.known_names()
        archive_meta = {
            "seahorse", "libmtp-runtime", "usbmuxd",
            "apparmor", "acl", "systemd-coredump",
            "rtkit", "at-spi2-core", "arc-theme", "mesa-utils", "vulkan-tools", "vainfo",
            "fonts-noto-cjk", "fonts-noto-mono", "libfuse2t64", "numlockx",
        }
        meta = config.package_list("nfua-os-desktop", folder="meta")
        rec = config.package_list("nfua-os-desktop-recommends", folder="meta")
        for pkg in sorted(archive_meta):
            self.assertIn(pkg, meta)
        for dep in meta + rec:
            self.assertIn(dep, known | archive_meta)     # built by this pipeline or approved archive dep
        self.assertEqual(config.package_list("nfua"), ["nfua-os-desktop"] + rec)
        for live in ("nfua-live", "nfua-calamares-settings"):
            self.assertIn(live, config.package_list("live-only"))
            self.assertNotIn(live, config.package_list("nfua-os-desktop", folder="meta"))
        for name in ("standard", "nvidia"):
            v = config.variant(name)
            self.assertIn("nfua", v["lists"])
            self.assertNotIn("m1-placeholder", v["lists"])       # dropped at the M3 integration (wave 1 landed)

    def test_nfua_os_nvidia_metapackage(self):
        from nfua_iso import localrepo
        want_depends = ["nvidia-settings", "nvidia-prime", "nvidia-vaapi-driver"]
        want_recommends = ["nvidia-driver-595-open", "linux-modules-nvidia-595-open-generic"]
        nv_list = config.package_list("nvidia")
        nv_meta = config.package_list("nfua-os-nvidia", folder="meta")
        nv_rec = config.package_list("nfua-os-nvidia-recommends", folder="meta")
        self.assertEqual(nv_meta, want_depends)
        self.assertEqual(nv_rec, want_recommends)
        self.assertEqual(nv_list, ["nfua-os-nvidia"] + want_recommends + want_depends)
        self.assertNotIn("nfua-os-nvidia", config.package_list("nfua-os-desktop", folder="meta"))
        self.assertNotIn("nfua-os-nvidia", config.packages(config.variant("standard")))
        self.assertIn("nfua-os-nvidia", config.packages(config.variant("nvidia")))
        out = paths.folder("debs-nvidia-test")
        deb = debs.build("nfua-os-nvidia", out)
        self.assertEqual(debs.lint(deb), [])
        localrepo.write([deb], when=1795793412)
        idx = localrepo.read_index()
        self.assertEqual(len(idx), 1)
        self.assertEqual(idx[0]["Package"], "nfua-os-nvidia")
        self.assertEqual(idx[0]["Section"], "metapackages")
        self.assertEqual(idx[0]["Depends"].split(", "), want_depends)
        self.assertEqual(idx[0]["Recommends"].split(", "), want_recommends)
        import shutil
        shutil.rmtree(localrepo.repo_dir(), ignore_errors=True)

    def test_installer_key(self):
        import unittest.mock
        good = {"name": "nfua-x", "package": "nfua-x", "commit": "a" * 40, "installer": "install-library.py"}
        text = "[[repo]]\n" + "".join("%s = %s\n" % (k, _toml(v)) for k, v in good.items())
        with unittest.mock.patch("builtins.open", unittest.mock.mock_open(read_data=text.encode())):
            self.assertEqual(sources.repos()[0]["installer"], "install-library.py")
        for bad in ("../x.py", "x.sh", "/abs.py"):
            t2 = text.replace("install-library.py", bad)
            with unittest.mock.patch("builtins.open", unittest.mock.mock_open(read_data=t2.encode())):
                with self.assertRaises(config.ConfigError, msg=bad):
                    sources.repos()
        from nfua_iso import builder
        cmd = builder.stage_command(paths.sub("standin-tree"), paths.sub("src"), paths.sub("stage", "x"),
                                    paths.sub("home-x"), installer="install-library.py")
        self.assertIn("/src/install-library.py", cmd)

    def test_gate_a(self):
        import tempfile
        from nfua_iso import gatea
        try:
            brand, rules = gatea.rules()
        except runner.BuildError as e:
            self.skipTest(str(e))
        import pwd
        user = pwd.getpwuid(os.getuid()).pw_name
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as src:
            _write(os.path.join(src, "LICENSE"), UNLICENSE)
            _write(os.path.join(src, "run.py"), "print(1)\n")
            res, probs = gatea.check_source("nfua-x", src, brand, rules)
            self.assertEqual(probs, {"personal": [], "licence": []})
            _write(os.path.join(src, "notes.py"), "OWNER = %r\n" % user)                 # planted personal detail
            os.remove(os.path.join(src, "LICENSE"))
            _write(os.path.join(src, "pic.png"), "\x89PNG fake")                         # a picture of unknown origin
            res, probs = gatea.check_source("nfua-x", src, brand, rules)
            self.assertTrue(probs["personal"])
            self.assertTrue(any("LICENSE" in p for p in probs["licence"]))
            self.assertTrue(any("pic.png" in p for p in probs["licence"]))
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as src:
            _write(os.path.join(src, "LICENSE"), UNLICENSE)
            os.makedirs(os.path.join(src, "tests"))
            _write(os.path.join(src, "tests", "fixture.png"), "\x89PNG fake")            # not shipped: no problem
            self.assertEqual(gatea.check_source("nfua-x", src, brand, rules)[1]["licence"], [])
        rows = {"nfua-x": {"brand": 3}, "nfua-y": {"brand": 0}}
        self.assertEqual(gatea.over_budget(rows, {"nfua-x": 3}), [])
        self.assertTrue(gatea.over_budget(rows, {"nfua-x": 2})[0].startswith("nfua-x: 3 brand-term hits"))
        self.assertTrue(gatea.over_budget({"nfua-z": {"brand": 1}}, {}))                 # no line = budget 0

    def test_gate_a_reads_the_shell(self):
        # one source of truth (wave 0b): a stand-in shell answers --brand-check ... --shipped --release --json
        import json
        import tempfile
        from nfua_iso import gatea, packages
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as sh:
            rows = [{"repo": "nfua-a", "shipped": {"brand": 4}, "personal": 0, "report": {"personal": []},
                     "release": ["licence: no LICENSE file at the repo root"]},
                    {"repo": "nfua-b", "shipped": {"brand": 0}, "personal": 1,
                     "report": {"personal": [{"file": "x.py", "line": 3, "label": "user"}]}, "release": []}]
            _write(os.path.join(sh, "nfua_shell.py"), "# --shipped exported\n")
            _write(os.path.join(sh, "licences.py"), "\n")
            _write(os.path.join(sh, "nfua-shell"), "import json, os, sys\n"
                   "open(os.environ['STANDIN_ARGS'], 'w').write(json.dumps(sys.argv[1:]))\n"
                   "print(%r)\nsys.exit(1)\n" % json.dumps(rows))
            old = os.environ.get("NFUA_SHELL")
            os.environ["NFUA_SHELL"] = sh
            os.environ["NFUA_COMMON"] = os.environ.get("NFUA_COMMON", "")
            argf = os.path.join(sh, "args.json")
            try:
                self.assertTrue(packages.shell_ok())
                import unittest.mock
                with unittest.mock.patch.object(packages, "shell_env",
                                                lambda: {"PATH": "/usr/bin:/bin", "STANDIN_ARGS": argf}):
                    got = gatea.check_all([{"name": "nfua-a"}, {"name": "nfua-b"}])
                with open(argf) as f:
                    args = json.load(f)
            finally:
                if old is None:
                    os.environ.pop("NFUA_SHELL", None)
                else:
                    os.environ["NFUA_SHELL"] = old
                if not os.environ.get("NFUA_COMMON"):
                    os.environ.pop("NFUA_COMMON", None)
        self.assertEqual(args, ["--brand-check", "--tree", paths.sub("src", "nfua-a"), "--tree", paths.sub("src", "nfua-b"),
                                "--shipped", "--release", "--json"])
        self.assertEqual(got["nfua-a"], {"personal": [], "licence": ["licence: no LICENSE file at the repo root"],
                                         "brand": 4, "via": "shell"})
        self.assertEqual(got["nfua-b"]["personal"], ["x.py:3 user"])

    def test_brand_budget_file_only_goes_down(self):
        import re
        import subprocess
        import tomllib
        from nfua_iso import gatea
        now = gatea.budgets()
        self.assertTrue(now)
        for repo_name, n in now.items():
            self.assertEqual(n, 0, (repo_name, n))                        # M5 Wave 3: zero shipped brand hits across the fleet
        self.assertTrue(gatea.budgets(table="icon_source"))
        self.assertTrue(gatea.budgets(table="icon_unassigned"))
        raised, sec = {}, None
        with open(gatea.BUDGET_FILE, encoding="utf-8") as f:
            for ln in f:
                s = ln.strip()
                m_sec = re.match(r"^\[([A-Za-z_]+)\]$", s)
                if m_sec:
                    sec = m_sec.group(1)
                    continue
                m = re.match(r'^"([^"]+)"\s*=\s*\d+.*raised \(', s)
                if m and sec:
                    raised.setdefault(sec, set()).add(m.group(1))
        main = next((os.path.join(b, "nfua-iso") for b in sources.default_apps_dirs()
                     if os.path.exists(os.path.join(b, "nfua-iso", ".git"))), None)
        if main is None:
            self.skipTest("the nfua-iso main checkout is not here")
        p = subprocess.run(["git", "-C", main, "show", "main:config/brand-budget.toml"], capture_output=True, text=True)
        if p.returncode != 0:
            self.skipTest("the main branch has no budget file yet (first seeding)")
        before = tomllib.loads(p.stdout)
        for table in gatea.TABLES:
            old = before.get(table, {})
            if not old:
                continue                                                # a new table: its first seed
            cur = gatea.budgets(table=table)
            for repo, n in cur.items():
                if table in gatea.TABLES and repo in raised.get(table, ()):
                    continue                                            # an approved raise, noted on its line
                self.assertLessEqual(n, old.get(repo, n), (table, repo))  # a budget never goes up
            for repo in old:
                self.assertIn(repo, cur, table)                         # nor is a line dropped (= 0 needs a 0)

    def test_licence_budget_class(self):
        from nfua_iso import gatea
        soft, hard = gatea.split_licence([
            "icons: a.app: source 'Set/x' is not under any source root (/r)",
            "icons: a.b: no source (a release needs the picture's source in a user set)",
            "x.png: no known licence (a picture that is not NFUA art)"])
        self.assertEqual(len(soft), 1)
        self.assertEqual(len(hard), 2)
        free, hard = gatea.split_unassigned(hard + ["icons: a.c: origin 'unknown' (a release needs \"ours\")"])
        self.assertEqual(len(free), 2)                                  # no source + unknown origin
        self.assertEqual(hard, ["x.png: no known licence (a picture that is not NFUA art)"])
        self.assertEqual(gatea.split_unassigned(["fonts/a.ttf: no source (a release needs the picture's source in a user set)"])[0], [])
        rows = {"nfua-x": {"icon_source": 3}}
        self.assertEqual(gatea.over_budget(rows, {"nfua-x": 3}, "icon_source", "icons", "icon_source"), [])
        self.assertTrue(gatea.over_budget(rows, {"nfua-x": 2}, "icon_source", "icons", "icon_source"))

    def test_lintian_parse_and_allow_list(self):
        import tempfile
        from nfua_iso import lintian
        out = ("E: nfua-demo: no-changelog usr/share/doc/nfua-demo/changelog.gz\n"
               "W: nfua-demo: uses-dpkg-database-directly [usr/x]\n"
               "E: nfua-other: diversion-for-unknown-file etc/x [preinst:3]\nN: note\n")
        tags = lintian.parse(out)
        self.assertEqual([t[:3] for t in tags], [("E", "nfua-demo", "no-changelog"),
                                                 ("W", "nfua-demo", "uses-dpkg-database-directly"),
                                                 ("E", "nfua-other", "diversion-for-unknown-file")])
        self.assertEqual(len(lintian.problems(tags, [])), 2)
        self.assertEqual(lintian.problems(tags, [("no-changelog", "*"), ("diversion-for-unknown-file", "nfua-other")]), [])
        self.assertEqual(len(lintian.problems(tags, [("diversion-for-unknown-file", "nfua-demo")])), 2)
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            _write(os.path.join(d, "a.txt"), "no-changelog\n")
            with self.assertRaises(runner.BuildError):                 # every line needs its reason
                lintian.allow_rules(os.path.join(d, "a.txt"))
        for tag, glob in lintian.allow_rules():
            self.assertRegex(tag, r"^[a-z0-9-]+$")
        cmd = lintian.command(paths.sub("standin-tree"), paths.sub("x"), ["a.deb"])
        self.assertIn("--net", cmd)
        self.assertIn("/debs/a.deb", cmd)

    def test_licence_report_only_for_quick_test_images(self):
        from nfua_iso import cli
        rc = cli.main(["build", "--licence-report"])
        self.assertEqual(rc, 2)
        with open(os.path.join(REPO, "nfua_iso", "image.py")) as f:
            text = f.read()
        self.assertIn('fatal += ["%s: personal: %s"', text)            # personal details stay fatal
        for suite in ("slow.sh", "installs.sh"):
            with open(os.path.join(REPO, "tests", suite)) as f:
                self.assertIn("build --quick --licence-report", f.read(), suite)


class FinalDefaults(unittest.TestCase):
    """Final M3 integration (2026-11-28): sharing in the image but off, the sambashare group for the first
    user, the boot step that gives Task Manager's GPU counter helper a real (v2) capability."""

    def test_sharing_packages_and_group(self):
        desk = config.package_list("desktop")
        self.assertIn("samba", desk)
        self.assertIn("wsdd-server", desk)
        users = _yaml(os.path.join(CAL, "modules", "users.conf"))
        groups = users["defaultGroups"]
        share = [g for g in groups if isinstance(g, dict) and g.get("name") == "sambashare"]
        self.assertEqual(share, [{"name": "sambashare", "must_exist": False, "system": True}])
        self.assertIn("sudo", groups)

    def run_hook26(self, enabled_after):
        import json
        import subprocess
        import tempfile
        root = tempfile.mkdtemp(prefix="mmdebstrap.nfuatest-", dir=paths.sub("tmp"))
        tools = tempfile.mkdtemp(prefix="nfua-iso-hook26-", dir=paths.build_dir())
        os.makedirs(os.path.join(root, "etc"))
        os.makedirs(os.path.join(root, "usr/lib/systemd/system"))
        for u in ("smbd.service", "nmbd.service", "wsdd-server.service"):
            open(os.path.join(root, "usr/lib/systemd/system", u), "w").close()
        os.makedirs(os.path.join(tools, "bin"))
        _write(os.path.join(tools, "bin", "chroot"), "#!/bin/sh\nshift\necho \"$*\" >> \"$NFUA_STANDIN\"\n"
               "[ \"$1 $2\" = 'systemctl is-enabled' ] && echo \"$NFUA_STATE\"\nexit 0\n")
        os.chmod(os.path.join(tools, "bin", "chroot"), 0o755)
        env = {"PATH": os.path.join(tools, "bin") + ":/usr/bin:/bin", "NFUA_ISO_CONFIG": paths.CONFIG,
               "NFUA_ISO_BUILD": paths.build_dir(), "NFUA_STANDIN": os.path.join(tools, "calls"),
               "NFUA_STATE": enabled_after}
        r = subprocess.run(["sh", os.path.join(paths.CONFIG, "hooks", "26-services-off.sh"), root], env=env,
                           capture_output=True, text=True)
        calls = open(os.path.join(tools, "calls")).read().splitlines() if os.path.exists(os.path.join(tools, "calls")) else []
        import shutil
        for d in (root, tools):
            shutil.rmtree(d, ignore_errors=True)
        return r, calls

    def test_hook_switches_sharing_off_and_enables_the_capability_step(self):
        r, calls = self.run_hook26("disabled")
        self.assertEqual(r.returncode, 0, r.stderr)
        for u in ("smbd.service", "nmbd.service", "wsdd-server.service"):
            self.assertIn("systemctl disable %s" % u, calls)
        self.assertNotIn("systemctl disable samba-ad-dc.service", calls)       # not in this fake image
        self.assertIn("systemctl enable nfua-pmu-capability.service", calls)
        r, calls = self.run_hook26("enabled")                                    # a service that stays on
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("still enabled", r.stderr)
        unit = os.path.join(paths.CONFIG, "files/common/etc/systemd/system/nfua-pmu-capability.service")
        with open(unit) as f:
            text = f.read()
        self.assertIn("ConditionPathExists=/usr/libexec/nfua/nfua-taskmgr-gpu-pmu", text)
        self.assertIn("ExecStart=/usr/libexec/nfua-os/pmu-capability", text)
        self.assertIn("WantedBy=multi-user.target", text)

    def test_qmp_typing_covers_shell_commands(self):
        from nfua_iso import qemu
        cmd = """(env; id) > ~/nfua-check-1.txt 2>&1 && echo '{"scale": 1.5}' | cat; a=$((1+2)) [x] # % ^ * ? ` \\ :"""
        keys = qemu.text_keys(cmd)
        self.assertEqual(len(keys), len(cmd))
        self.assertEqual(keys[cmd.index("~")], ["shift", "grave_accent"])
        self.assertEqual(keys[cmd.index("|")], ["shift", "backslash"])

    def test_capability_step_sets_only_a_missing_or_namespaced_cap(self):
        import subprocess
        import tempfile
        step = os.path.join(paths.CONFIG, "files/common/usr/libexec/nfua-os/pmu-capability")
        self.assertTrue(os.access(step, os.X_OK))
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            helper = os.path.join(d, "pmu")
            open(helper, "w").close()
            os.makedirs(os.path.join(d, "bin"))
            _write(os.path.join(d, "bin", "setcap"), "#!/bin/sh\necho \"$*\" >> \"$CALLS\"\n")
            os.chmod(os.path.join(d, "bin", "setcap"), 0o755)
            env = {"PATH": os.path.join(d, "bin") + ":/usr/bin:/bin", "NFUA_PMU_HELPER": helper,
                   "CALLS": os.path.join(d, "calls")}
            r = subprocess.run(["sh", step], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0)
            with open(os.path.join(d, "calls")) as f:
                self.assertEqual(f.read().split(), ["cap_perfmon=ep", helper])  # no capability yet: set it
            r = subprocess.run(["sh", step], env=dict(env, NFUA_PMU_HELPER=os.path.join(d, "gone")),
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0)                                   # no helper: nothing, no failure


def hashlib_md5(data):
    import hashlib
    return hashlib.md5(data).hexdigest()


def _toml(v):
    if isinstance(v, list):
        return "[" + ", ".join('"%s"' % x for x in v) + "]"
    return '"%s"' % v


class Gate(unittest.TestCase):
    def test_selftest_catches_planted_leaks(self):
        ok, lines = gate.selftest()
        self.assertTrue(ok, "\n".join(lines))

    def test_m85_file_and_xdg_mime_dispatch_smoke(self):
        import shutil
        import subprocess
        import tempfile
        if not (shutil.which("file") and shutil.which("xdg-mime")):
            self.skipTest("file or xdg-mime missing on host")
        env = dict(os.environ, XDG_CURRENT_DESKTOP="NFUA:XFCE")
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            txt = os.path.join(d, "note.txt")
            png = os.path.join(d, "sample.png")
            _write(txt, "hello nfua\n")
            with open(png, "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00")
            r_file = subprocess.run(["file", "-b", "--mime-type", png], capture_output=True, text=True, env=env)
            self.assertEqual(r_file.returncode, 0, r_file.stderr)
            self.assertEqual(r_file.stdout.strip(), "image/png")
            r_mime = subprocess.run(["xdg-mime", "query", "filetype", txt], capture_output=True, text=True, env=env)
            self.assertEqual(r_mime.returncode, 0, r_mime.stderr)
            self.assertTrue(r_mime.stdout.strip().startswith("text/plain"), r_mime.stdout)
            if shutil.which("gio"):
                r_gio = subprocess.run(["gio", "info", "-a", "standard::content-type", txt],
                                       capture_output=True, text=True, env=env)
                self.assertEqual(r_gio.returncode, 0, r_gio.stderr)
                self.assertIn("text/plain", r_gio.stdout)


class VerifyM152(unittest.TestCase):
    """M-152 mandatory real-entrypoint (`run.py` under `QT_QPA_PLATFORM=offscreen`) GUI launch smoke check."""

    def test_verify_rootfs_catches_startup_crashes(self):
        import io
        import tarfile
        import tempfile
        from nfua_iso import verify
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            tar_path = os.path.join(d, "rootfs.tar")
            good_run = (
                "import os, socket, sys\n"
                "rt = os.environ['XDG_RUNTIME_DIR']\n"
                "sock_path = os.path.join(rt, 'nfua-good-%d.sock' % os.getuid())\n"
                "s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)\n"
                "s.bind(sock_path)\n"
                "s.listen(4)\n"
                "while True:\n"
                "    c, _ = s.accept()\n"
                "    cmd = c.recv(64).decode().strip()\n"
                "    if cmd == 'PING':\n"
                "        c.sendall(b'PONG\\n')\n"
                "        c.close()\n"
                "    elif cmd == 'QUIT':\n"
                "        c.sendall(b'OK\\n')\n"
                "        c.close()\n"
                "        break\n"
                "s.close()\n"
            ).encode()
            bad_run = b"raise NameError('planted_missing_symbol')\n"
            with tarfile.open(tar_path, "w") as t:
                for rel, payload in (
                    ("./usr/lib/nfua/nfua-good/run.py", good_run),
                    ("./usr/lib/nfua/nfua-bad/run.py", bad_run),
                ):
                    ti = tarfile.TarInfo(rel)
                    ti.size = len(payload)
                    ti.mode = 0o644
                    t.addfile(ti, io.BytesIO(payload))
            ok_good, res_good = verify.verify_rootfs(tar_path, apps=(("nfua-good", (), "quit"),))
            self.assertTrue(ok_good, res_good)
            ok_both, res_both = verify.verify_rootfs(
                tar_path, apps=(("nfua-good", (), "quit"), ("nfua-bad", (), "quit")))
            self.assertFalse(ok_both)
            bad_row = [r for r in res_both if r["app"] == "nfua-bad"][0]
            self.assertFalse(bad_row["ok"])
            self.assertIn("NameError", bad_row["stderr"])

    def test_ask_socket_handles_long_sun_path(self):
        import socket
        import tempfile
        import threading
        from nfua_iso import verify
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            deep = os.path.join(d, "a" * 50, "b" * 50)
            os.makedirs(deep)
            sock_path = os.path.join(deep, "test.sock")
            self.assertGreater(len(sock_path.encode()), 107)
            dfd = os.open(deep, os.O_RDONLY | os.O_DIRECTORY)
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                srv.bind("/proc/self/fd/%d/test.sock" % dfd)
                srv.listen(1)
                def serve():
                    c, _ = srv.accept()
                    c.recv(64)
                    c.sendall(b"PONG\n")
                    c.close()
                th = threading.Thread(target=serve, daemon=True)
                th.start()
                self.assertEqual(verify._ask_socket(sock_path, "PING"), "PONG")
                th.join(timeout=2)
            finally:
                srv.close()
                os.close(dfd)

    def test_m152_real_qt_gui_apps_offscreen(self):
        try:
            import PyQt6  # noqa: F401
        except ImportError:
            self.skipTest("PyQt6 not installed on host")
        from nfua_iso import verify
        if not gate.library_dir():
            self.skipTest("nfua-common not present beside nfua-iso")
        for app_name, _args, _shut in verify.KEY_QT_GUI_APPS:
            try:
                sources.repo_dir(app_name)
            except runner.BuildError:
                self.skipTest("repo %s not present beside nfua-iso" % app_name)
        ok, results = verify.verify_repos()
        self.assertTrue(ok, verify.format_report("M-152", results))
        self.assertEqual([r["app"] for r in results], [a[0] for a in verify.KEY_QT_GUI_APPS])


class VerifyFirmwareM162(unittest.TestCase):
    """M-162 Intel Bluetooth firmware presence verification in rootfs.tar."""

    def _make_tar(self, path, entries):
        import io
        import tarfile
        with tarfile.open(path, "w") as t:
            for rel, spec in entries:
                ti = tarfile.TarInfo(rel)
                if isinstance(spec, tuple) and spec[0] == "link":
                    ti.type = tarfile.SYMTYPE
                    ti.linkname = spec[1]
                    t.addfile(ti)
                else:
                    ti.size = len(spec)
                    ti.mode = 0o644
                    t.addfile(ti, io.BytesIO(spec))

    def test_verify_firmware_passes_and_fails(self):
        import tempfile
        import unittest.mock
        from nfua_iso import verify
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            missing_tar = os.path.join(d, "missing.tar")
            with self.assertRaises(runner.BuildError):
                verify.verify_firmware(missing_tar)

            empty_tar = os.path.join(d, "none.tar")
            self._make_tar(empty_tar, [("./etc/hostname", b"nfua-os\n")])
            with self.assertRaises(runner.BuildError):
                verify.verify_firmware(empty_tar)

            zero_tar = os.path.join(d, "zero.tar")
            self._make_tar(zero_tar, [("./usr/lib/firmware/intel/ibt-20-0-3.sfi.zst", b"")])
            with self.assertRaises(runner.BuildError):
                verify.verify_firmware(zero_tar)

            no_ax200_tar = os.path.join(d, "no_ax200.tar")
            self._make_tar(no_ax200_tar, [("./usr/lib/firmware/intel/ibt-19-0-4.sfi.zst", b"fw")])
            with self.assertRaises(runner.BuildError):
                verify.verify_firmware(no_ax200_tar)

            dangling_tar = os.path.join(d, "dangling.tar")
            self._make_tar(dangling_tar, [
                ("./usr/lib/firmware/intel/ibt-19-0-4.sfi.zst", b"fw"),
                ("./usr/lib/firmware/intel/ibt-20-1-3.sfi.zst", ("link", "ibt-missing.sfi.zst")),
            ])
            with self.assertRaises(runner.BuildError):
                verify.verify_firmware(dangling_tar)

            ok_usr_tar = os.path.join(d, "ok_usr.tar")
            self._make_tar(ok_usr_tar, [("./usr/lib/firmware/intel/ibt-20-0-3.sfi.zst", b"fwbytes")])
            self.assertEqual(verify.verify_firmware(ok_usr_tar), ["usr/lib/firmware/intel/ibt-20-0-3.sfi.zst"])

            ok_lib_tar = os.path.join(d, "ok_lib.tar")
            self._make_tar(ok_lib_tar, [("./lib/firmware/intel/ibt-20-1-3.sfi", b"fwbytes")])
            self.assertEqual(verify.verify_firmware(ok_lib_tar), ["lib/firmware/intel/ibt-20-1-3.sfi"])

            ok_link_tar = os.path.join(d, "ok_link.tar")
            self._make_tar(ok_link_tar, [
                ("./usr/lib/firmware/intel/ibt-0040-0041.sfi.zst", b"fwbytes"),
                ("./usr/lib/firmware/intel/ibt-20-1-3.sfi.zst", ("link", "ibt-0040-0041.sfi.zst")),
            ])
            self.assertEqual(
                verify.verify_firmware(ok_link_tar),
                ["usr/lib/firmware/intel/ibt-0040-0041.sfi.zst", "usr/lib/firmware/intel/ibt-20-1-3.sfi.zst"],
            )

            with unittest.mock.patch("nfua_iso.image.tar_path", return_value=no_ax200_tar):
                with self.assertRaises(runner.BuildError):
                    verify.check_variant({"variant": "standard"})


class Wave3Acceptance(unittest.TestCase):
    """M5 Wave 3 fixes: G-01, G-02, G-03, G-07, G-09, G-11, G-12, N-01, N-04, N-06, N-08, N-29, N-30."""

    def test_g01_squashfs_root_args_and_gate_check(self):
        import io
        import shutil
        import subprocess
        import tarfile
        import tempfile
        import unittest.mock
        from nfua_iso import live
        if not (shutil.which("sqfstar") and shutil.which("unsquashfs")):
            self.skipTest("sqfstar or unsquashfs missing")
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            tar_p = os.path.join(d, "in.tar")
            with tarfile.open(tar_p, "w") as t:
                info = tarfile.TarInfo("etc/hostname")
                data = b"nfua-os\n"
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
            bad_sq = os.path.join(d, "bad.squashfs")
            with open(tar_p, "rb") as src:
                subprocess.run(["sqfstar", "-root-mode", "0775", bad_sq], stdin=src, check=True, stdout=subprocess.DEVNULL)
            probs = gate.check_squashfs(bad_sq)
            self.assertTrue(probs)
            self.assertIn("expected drwxr-xr-x root/root", probs[0])

            good_sq = os.path.join(d, "good.squashfs")
            with open(tar_p, "rb") as src:
                subprocess.run(["sqfstar", "-root-uid", "0", "-root-gid", "0", "-root-mode", "0755", good_sq],
                               stdin=src, check=True, stdout=subprocess.DEVNULL)
            self.assertEqual(gate.check_squashfs(good_sq), [])

            calls = []
            def fake_run(cmd, log, **kw):
                calls.append(cmd)
                part = [a for a in cmd if isinstance(a, str) and a.endswith(".part")][0]
                open(part, "wb").close()
            v = {"variant": "unit-g01", "compression": "xz", "quick_compression": "zstd"}
            with unittest.mock.patch.dict(os.environ, {"NFUA_ISO_BUILD": d}), \
                 unittest.mock.patch("nfua_iso.runner.tool", side_effect=lambda *a: list(a)), \
                 unittest.mock.patch("nfua_iso.runner.run", side_effect=fake_run), \
                 unittest.mock.patch("nfua_iso.gate.check_squashfs", return_value=[]):
                os.makedirs(os.path.join(d, "unit-g01"), exist_ok=True)
                live.squashfs(v, tar_p, quick=True)
            self.assertEqual(len(calls), 1)
            for flag in ("-root-uid", "0", "-root-gid", "0", "-root-mode", "0755"):
                self.assertIn(flag, calls[0])

    def test_g02_g03_n06_n08_packages_and_configs(self):
        import subprocess
        import tempfile
        base = set(config.package_list("base"))
        desk = set(config.package_list("desktop"))
        fonts = set(config.package_list("fonts"))
        meta = set(config.package_list("nfua-os-desktop", folder="meta"))
        all_pkgs = base | desk | fonts
        want = {"apparmor", "acl", "systemd-coredump", "rtkit", "at-spi2-core",
                "arc-theme", "mesa-utils", "vulkan-tools", "vainfo", "fonts-noto-cjk"}
        self.assertTrue(want <= all_pkgs, sorted(want - all_pkgs))
        self.assertTrue(want <= meta, sorted(want - meta))
        self.assertNotIn("thermald", set(config.package_list("never")))
        self.assertIn("thermald", base)

        unit = os.path.join(paths.CONFIG, "files/common/etc/systemd/system/cups-browsed.service.d/10-nfua-after.conf")
        self.assertFalse(os.path.exists(os.path.join(paths.CONFIG, "files/common/etc/systemd/system/cups-browsed.service")))
        with open(unit) as f:
            txt = "\n".join(ln for ln in f.read().splitlines() if not ln.lstrip().startswith("#"))
        self.assertNotIn("network-online.target", txt)
        self.assertIn("After=cups.service", txt)

        ntp = os.path.join(paths.CONFIG, "files/common/etc/chrony/sources.d/nfua-ntp-pools.sources")
        with open(ntp) as f:
            ntxt = f.read()
        self.assertIn("pool.ntp.org", ntxt)
        self.assertNotIn("ubuntu", ntxt.lower())

        os.makedirs(paths.sub("tmp"), exist_ok=True)
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d, \
             tempfile.TemporaryDirectory(prefix="mmdebstrap.nfuatest-", dir=paths.sub("tmp")) as root:
            os.makedirs(os.path.join(root, "etc/samba"))
            os.makedirs(os.path.join(root, "etc/chrony/sources.d"))
            os.makedirs(os.path.join(root, "etc/chrony/conf.d"))
            os.makedirs(os.path.join(root, "usr/lib/systemd/system"))
            os.makedirs(os.path.join(d, "bin"))
            _write(os.path.join(root, "etc/samba/smb.conf"), "[global]\n   server string = %h server (Samba, Upstream)\n")
            _write(os.path.join(root, "etc/chrony/sources.d/nfua-ntp-pools.sources"), ntxt)
            _write(os.path.join(root, "etc/chrony/sources.d/ubuntu-ntp-pools.sources"), "pool ntp.example.invalid\n")
            _write(os.path.join(root, "etc/chrony/conf.d/ubuntu-nts.conf"), "server nts.example.invalid\n")
            _write(os.path.join(d, "bin/chroot"), "#!/bin/sh\nexit 0\n")
            os.chmod(os.path.join(d, "bin/chroot"), 0o755)
            env = {"PATH": os.path.join(d, "bin") + ":/usr/bin:/bin", "NFUA_ISO_CONFIG": paths.CONFIG,
                   "NFUA_ISO_BUILD": paths.build_dir()}
            r26 = subprocess.run(["sh", os.path.join(paths.CONFIG, "hooks/26-services-off.sh"), root],
                                 env=env, capture_output=True, text=True)
            self.assertEqual(r26.returncode, 0, r26.stderr)
            with open(os.path.join(root, "etc/samba/smb.conf")) as f:
                smb = f.read()
            self.assertIn("server string = %h (NFUA OS)", smb)
            self.assertNotIn("ubuntu", smb.lower())
            r90 = subprocess.run(["sh", os.path.join(paths.CONFIG, "hooks/90-identity.sh"), root],
                                 env=env, capture_output=True, text=True)
            self.assertEqual(r90.returncode, 0, r90.stderr)
            self.assertFalse(os.path.exists(os.path.join(root, "etc/chrony/sources.d/ubuntu-ntp-pools.sources")))
            self.assertFalse(os.path.exists(os.path.join(root, "etc/chrony/conf.d/ubuntu-nts.conf")))
            self.assertTrue(os.path.exists(os.path.join(root, "etc/chrony/sources.d/nfua-ntp-pools.sources")))

    def test_n04_journal_group_and_acl_tmpfiles(self):
        users = _yaml(os.path.join(CAL, "modules", "users.conf"))
        groups = users["defaultGroups"]
        j = [g for g in groups if isinstance(g, dict) and g.get("name") == "systemd-journal"]
        self.assertEqual(j, [{"name": "systemd-journal", "must_exist": False, "system": True}])
        conf = os.path.join(paths.CONFIG, "files/common/etc/tmpfiles.d/nfua-journal-acl.conf")
        with open(conf) as f:
            txt = f.read()
        self.assertIn("/var/log/journal", txt)
        self.assertIn("d:group:adm:r-x", txt)
        self.assertIn("group:adm:r-x", txt)

    def test_g09_nvidia_lists_keeps_linux_firmware_nvidia_graphics(self):
        import subprocess
        import tempfile
        os.makedirs(paths.sub("tmp"), exist_ok=True)
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d, \
             tempfile.TemporaryDirectory(prefix="mmdebstrap.nfuatest-", dir=paths.sub("tmp")) as root:
            os.makedirs(os.path.join(root, "etc"))
            os.makedirs(os.path.join(root, "usr/share/nfua-live"))
            os.makedirs(os.path.join(root, "var/lib/dpkg"))
            os.makedirs(os.path.join(d, "bin"))
            _write(os.path.join(root, "usr/share/nfua-live/remove-packages.list"), "")
            pkgs = ("nvidia-driver-595-open", "nvidia-firmware-595-595.45.04",
                    "linux-firmware-nvidia-graphics", "xserver-xorg-video-nvidia-595")
            _write(os.path.join(root, "var/lib/dpkg/status"),
                   "".join("Package: %s\nStatus: install ok installed\n\n" % p for p in pkgs))
            _write(os.path.join(d, "bin/chroot"),
                   "#!/bin/sh\nshift\n[ \"$1\" = apt-get ] || exit 9\n"
                   "for p in nvidia-driver-595-open nvidia-firmware-595-595.45.04 "
                   "xserver-xorg-video-nvidia-595; do printf 'Purg %s [1]\\n' \"$p\"; done\n")
            os.chmod(os.path.join(d, "bin/chroot"), 0o755)
            env = {"PATH": os.path.join(d, "bin") + ":/usr/bin:/bin", "NFUA_ISO_CONFIG": paths.CONFIG,
                   "NFUA_ISO_BUILD": paths.build_dir(), "NFUA_ISO_VARIANT": "nvidia"}
            r = subprocess.run(["sh", os.path.join(paths.CONFIG, "hooks/77-nvidia-lists.sh"), root],
                               env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(root, "usr/share/nfua-live/remove-nvidia.list")) as f:
                lines = set(f.read().splitlines())
            self.assertIn("nvidia-driver-595-open", lines)
            self.assertIn("nvidia-firmware-595-595.45.04", lines)
            self.assertIn("xserver-xorg-video-nvidia-595", lines)
            self.assertNotIn("linux-firmware-nvidia-graphics", lines)

    def test_n30_live_rtc_hook(self):
        import subprocess
        import tempfile
        unit = os.path.join(LIVE, "usr/lib/systemd/system/nfua-live-rtc.service")
        with open(unit) as f:
            utxt = f.read()
        self.assertIn("ExecStart=/usr/libexec/nfua-live/live-rtc", utxt)
        script = os.path.join(LIVE, "usr/libexec/nfua-live/live-rtc")
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            proc = os.path.join(d, "proc")
            etc = os.path.join(d, "etc")
            bin_d = os.path.join(d, "bin")
            os.makedirs(proc); os.makedirs(etc); os.makedirs(bin_d)
            _write(os.path.join(proc, "cmdline"), "BOOT_IMAGE=/casper/vmlinuz boot=casper quiet\n")
            _write(os.path.join(etc, "adjtime"), "0.0 0 0.0\n0\nUTC\n")
            _write(os.path.join(bin_d, "os-prober"), "#!/bin/sh\necho '/dev/nvme0n1p1@/efi/OtherOS/Boot/bootx64.efi:OtherOS Boot Manager:OtherOS:efi'\n")
            _write(os.path.join(bin_d, "hwclock"), "#!/bin/sh\necho \"$*\" > \"$CALLS\"\n")
            os.chmod(os.path.join(bin_d, "os-prober"), 0o755)
            os.chmod(os.path.join(bin_d, "hwclock"), 0o755)
            calls = os.path.join(d, "hwclock.calls")
            env = {"PATH": bin_d + ":/usr/bin:/bin", "NFUA_LIVE_PROC": proc, "NFUA_LIVE_ETC": etc, "CALLS": calls}
            r = subprocess.run(["sh", script], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(etc, "adjtime")) as f:
                self.assertTrue(f.read().endswith("\nLOCAL\n"))
            with open(calls) as f:
                self.assertEqual(f.read().strip(), "--hctosys --localtime --noadjfile")

    def test_release_signing_and_docs(self):
        import shutil
        import subprocess
        import tempfile
        from nfua_iso import release
        if not shutil.which("gpg"):
            self.skipTest("gpg missing")
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            gnupg = os.path.join(d, "gnupg")
            os.makedirs(gnupg, mode=0o700)
            env = {"PATH": runner.CLEAN_PATH, "GNUPGHOME": gnupg, "LC_ALL": "C.UTF-8"}
            batch = (
                "%no-protection\nKey-Type: eddsa\nKey-Curve: ed25519\nKey-Usage: sign\n"
                "Name-Real: NFUA OS Test Key\nName-Email: test@nfuaos.invalid\nExpire-Date: 0\n%commit\n"
            )
            subprocess.run(["gpg", "--batch", "--gen-key"], input=batch, text=True, env=env,
                           check=True, capture_output=True)
            out = os.path.join(d, "out")
            os.makedirs(out)
            iso_p = os.path.join(out, "nfua-os-beta1-amd64.iso")
            with open(iso_p, "wb") as f:
                f.write(b"fake-iso-bytes\n")
            man_p = os.path.join(out, "nfua-os-beta1-amd64.manifest")
            with open(man_p, "w") as f:
                f.write("bash\t5.2\n")
            sums_p = os.path.join(out, "SHA256SUMS")
            with open(sums_p, "w") as f:
                f.write("0" * 64 + "  nfua-os-beta1-amd64.iso\n")
            release.write_docs(out, version="beta1")
            signed = release.sign_release(out, gnupg_home=gnupg)
            self.assertEqual(signed, [sums_p + ".asc", iso_p + ".asc"])
            with open(os.path.join(out, "README.txt"), encoding="utf-8") as f:
                rtxt = f.read()
            self.assertIn("NFUA OS 26.04 Beta (beta1, amd64)", rtxt)
            self.assertIn("not affiliated with, endorsed by, or sponsored by Canonical Ltd.", rtxt)
            self.assertIn("https://packages.mozilla.org", rtxt)
            self.assertIn("NVIDIA-LICENSE.txt", rtxt)
            self.assertIn(release.RELEASE_KEY_FPR, rtxt)
            self.assertIn("multiverse", rtxt)
            self.assertIn("Flathub", rtxt)
            self.assertIn("https://dl.nfuaos.org/apt", rtxt)
            self.assertIn(release.R2_BASE_URL + "/beta1/NFUA-RELEASE-KEY.asc", rtxt)
            self.assertIn(release.R2_BASE_URL + "/beta1/sources/", rtxt)
            with open(os.path.join(out, "GPL-SOURCE-OFFER.txt"), encoding="utf-8") as f:
                gtxt = f.read()
            self.assertIn("NFUA OS beta1 Written Source Code Offer", gtxt)
            self.assertIn("hinoobfromua@gmail.com", gtxt)
            self.assertIn("NoobFromUA / NFUA OS Project", gtxt)
            self.assertIn("GPLv3 Section 6(d)", gtxt)
            self.assertIn("unless a package's /usr/share/doc/<package>/copyright says otherwise", " ".join(gtxt.split()))
            self.assertNotIn(".invalid", rtxt)
            self.assertNotIn(".invalid", gtxt)
            self.assertTrue(os.path.isfile(sums_p + ".asc"))
            self.assertTrue(os.path.isfile(iso_p + ".asc"))
            subprocess.run(["gpg", "--verify", sums_p + ".asc", sums_p],
                           env=env, check=True, capture_output=True)
            subprocess.run(["gpg", "--verify", iso_p + ".asc", iso_p],
                           env=env, check=True, capture_output=True)
            repo = os.path.join(d, "apt")
            os.makedirs(repo)
            rel_p = os.path.join(repo, "Release")
            with open(rel_p, "w") as f:
                f.write("Origin: NFUA OS\nSuite: resolute\n")
            release.sign_apt_repo(repo, gnupg_home=gnupg)
            subprocess.run(["gpg", "--verify", os.path.join(repo, "Release.gpg"), rel_p],
                           env=env, check=True, capture_output=True)
            subprocess.run(["gpg", "--verify", os.path.join(repo, "InRelease")],
                           env=env, check=True, capture_output=True)


class Beta1ComplianceAndKeyring(unittest.TestCase):
    """Step 14 Beta 1: M-180 wallpaper, nfua-keyring split & upgrade, online subkey signing,
    NVIDIA-LICENSE.txt extraction + gate C, and gplsources.py collection/verification."""

    def test_m180_default_desktop_wallpaper(self):
        self.assertEqual(gate.DESKTOP_PICTURE, "usr/share/backgrounds/nfua/nfua-crimson-chevron-4k.jpg")
        self.assertEqual(gate.GREETER_PICTURE, "usr/share/backgrounds/nfua/nfua-crimson-chevron-4k.jpg")

    def test_nfua_keyring_package_and_upgrade_compatibility(self):
        import shutil
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            kr_deb = debs.build("nfua-keyring", d)
            rel_deb = debs.build("nfua-release", d)
            self.assertEqual(debs.lint(kr_deb), [])
            self.assertEqual(debs.lint(rel_deb), [])
            kr_ctl = debs.control(subprocess.check_output(["dpkg-deb", "-f", kr_deb], text=True))
            rel_ctl = debs.control(subprocess.check_output(["dpkg-deb", "-f", rel_deb], text=True))
            self.assertEqual(kr_ctl["Package"], "nfua-keyring")
            self.assertEqual(kr_ctl["Replaces"], "nfua-release (<< 1.2)")
            self.assertEqual(kr_ctl["Breaks"], "nfua-release (<< 1.2)")
            self.assertIn("nfua-keyring", rel_ctl["Depends"])

            kr_files = {m.name.lstrip("./") for m, _ in debs.data_members(kr_deb) if m.isreg()}
            rel_files = {m.name.lstrip("./") for m, _ in debs.data_members(rel_deb) if m.isreg()}
            self.assertIn(gate.NFUA_KEYRING_REL, kr_files)
            self.assertNotIn(gate.NFUA_KEYRING_REL, rel_files)
            self.assertEqual(kr_files & rel_files, set())

            meta = config.package_list("nfua-os-desktop", folder="meta")
            self.assertEqual(meta.index("nfua-keyring") + 1, meta.index("nfua-release"))

            root = os.path.join(d, "root")
            ctl = os.path.join(d, "ctl")
            rel_ctl_dir = os.path.join(d, "relctl")
            os.makedirs(os.path.join(root, "var/lib/dpkg/info"))
            open(os.path.join(root, "var/lib/dpkg/diversions"), "w").close()
            open(os.path.join(root, "var/lib/dpkg/status"), "w").close()
            for p, txt in BASE_FILES.items():
                dst = os.path.join(root, p.lstrip("/"))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                _write(dst, txt)
            os.symlink("../usr/lib/os-release", os.path.join(root, "etc/os-release"))

            subprocess.run(["dpkg-deb", "-e", kr_deb, ctl], check=True)
            subprocess.run(["dpkg-deb", "-e", rel_deb, rel_ctl_dir], check=True)
            env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "DPKG_ROOT": root}

            # Simulate upgrading from nfua-release 1.1 (which previously created the keyring symlink)
            kr_dir = os.path.join(root, "usr/share/keyrings")
            os.makedirs(kr_dir, exist_ok=True)
            os.symlink("nfuaos-archive-keyring.gpg", os.path.join(kr_dir, "nfuaos.gpg"))
            subprocess.run(["sh", os.path.join(rel_ctl_dir, "preinst"), "upgrade", "1.1"], env=env, check=True)
            subprocess.run(["dpkg-deb", "-x", kr_deb, root], check=True)
            subprocess.run(["dpkg-deb", "-x", rel_deb, root], check=True)
            subprocess.run(["sh", os.path.join(ctl, "postinst"), "configure"], env=env, check=True)
            subprocess.run(["sh", os.path.join(rel_ctl_dir, "postinst"), "configure", "1.1"], env=env, check=True)
            self.assertEqual(os.readlink(os.path.join(kr_dir, "nfuaos.gpg")), "nfuaos-archive-keyring.gpg")
            self.assertTrue(os.path.isfile(os.path.join(kr_dir, "nfuaos-archive-keyring.gpg")))

            # Removing nfua-release 1.2 keeps nfua-keyring's symlink intact
            os.remove(os.path.join(root, "usr/lib/os-release"))
            subprocess.run(["sh", os.path.join(rel_ctl_dir, "postrm"), "remove"], env=env, check=True)
            self.assertEqual(os.readlink(os.path.join(kr_dir, "nfuaos.gpg")), "nfuaos-archive-keyring.gpg")

            # Removing nfua-keyring removes the symlink cleanly
            os.remove(os.path.join(kr_dir, "nfuaos-archive-keyring.gpg"))
            subprocess.run(["sh", os.path.join(ctl, "postrm"), "remove"], env=env, check=True)
            self.assertFalse(os.path.lexists(os.path.join(kr_dir, "nfuaos.gpg")))
            shutil.rmtree(root, ignore_errors=True)

    def test_online_signing_subkey_with_stripped_master(self):
        import shutil
        import subprocess
        import tempfile
        from nfua_iso import release
        if not shutil.which("gpg"):
            self.skipTest("gpg missing")
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            offline = os.path.join(d, "offline")
            online = os.path.join(d, "online")
            os.makedirs(offline, mode=0o700)
            os.makedirs(online, mode=0o700)
            env_off = {"PATH": runner.CLEAN_PATH, "GNUPGHOME": offline, "LC_ALL": "C.UTF-8"}
            batch = (
                "%no-protection\nKey-Type: eddsa\nKey-Curve: ed25519\nKey-Usage: cert\n"
                "Subkey-Type: eddsa\nSubkey-Curve: ed25519\nSubkey-Usage: sign\n"
                "Name-Real: NFUA OS Subkey Test\nName-Email: test@nfuaos.invalid\nExpire-Date: 0\n%commit\n"
            )
            subprocess.run(["gpg", "--batch", "--gen-key"], input=batch, text=True, env=env_off,
                           check=True, capture_output=True)
            sub_sec = subprocess.check_output(
                ["gpg", "--batch", "--export-secret-subkeys"], env=env_off
            )
            env_on = {"PATH": runner.CLEAN_PATH, "GNUPGHOME": online, "LC_ALL": "C.UTF-8"}
            subprocess.run(["gpg", "--batch", "--import"], input=sub_sec, env=env_on,
                           check=True, capture_output=True)
            colon = subprocess.check_output(
                ["gpg", "--list-secret-keys", "--with-colons"], env=env_on, text=True
            )
            self.assertIn(":#:", colon)
            self.assertIn(":+:", colon)
            chosen = release._signing_key(release._gpg_env(online))
            self.assertTrue(chosen.endswith("!"), chosen)

            payload = os.path.join(d, "SHA256SUMS")
            _write(payload, "0" * 64 + "  nfua-os-beta1-amd64.iso\n")
            asc = release.detach_sign(payload, gnupg_home=online)
            subprocess.run(["gpg", "--verify", asc, payload], env=env_on, check=True, capture_output=True)

    def test_nvidia_license_extraction_and_gate_c(self):
        import io
        import tarfile
        import tempfile
        from nfua_iso import release
        sample = (
            "Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/\n"
            "Upstream-Name: NVIDIA Linux Display Drivers\n\n"
            "Files: *\n"
            "Copyright: 1993-2015 NVIDIA Corporation.\n"
            "License: NVIDIA-graphics-drivers\n\n"
            "License: NVIDIA-graphics-drivers\n"
            " NVIDIA Driver License Agreement\n"
            " .\n"
            " This legal agreement is between you and NVIDIA Corporation.\n"
            " .\n"
            " 1. License.\n"
            " .\n"
            " 1.1 Subject to the terms of this Agreement...\n"
            " .\n"
            " (v. February 25, 2025)\n"
            "Comment:\n"
            " End of agreement.\n"
        )
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            tar_p = os.path.join(d, "nv.tar")
            with tarfile.open(tar_p, "w") as t:
                raw = sample.encode("utf-8")
                ti = tarfile.TarInfo("./usr/share/doc/nvidia-driver-595-open/copyright")
                ti.size = len(raw)
                t.addfile(ti, io.BytesIO(raw))
            lic = release.extract_nvidia_license(tar_p)
            self.assertTrue(lic.startswith("NVIDIA Driver License Agreement\n"))
            self.assertIn("1.1 Subject to the terms of this Agreement...", lic)
            self.assertIn("NVIDIA Corporation", lic)
            self.assertTrue(lic.rstrip().endswith("(v. February 25, 2025)"))
            self.assertNotIn("Comment:", lic)

            if os.path.isfile("/usr/share/doc/nvidia-driver-595-open/copyright"):
                host_lic = release.extract_nvidia_license("/")
                self.assertIn("NVIDIA Driver License Agreement", host_lic)
                self.assertIn("1.1 Subject to the terms", host_lic)
                self.assertIn("NVIDIA Corporation", host_lic)
                self.assertTrue(host_lic.rstrip().endswith("(v. February 25, 2025)"))

            if not gate.library_dir():
                self.skipTest("nfua-common not present")
            nv_v = {"variant": "unit-nv", "lists": ["base", "nvidia"]}
            std_v = {"variant": "unit-std", "lists": ["base"]}
            nv_iso = paths.folder("unit-nv", "iso")
            std_iso = paths.folder("unit-std", "iso")
            self.assertIn("nvidia-license", {h[0] for h in gate.check_iso(nv_v).hits})
            _write(os.path.join(nv_iso, "NVIDIA-LICENSE.txt"), "short")
            self.assertIn("nvidia-license", {h[0] for h in gate.check_iso(nv_v).hits})
            _write(os.path.join(nv_iso, "NVIDIA-LICENSE.txt"), lic)
            self.assertEqual(gate.check_iso(nv_v).hits, [])
            self.assertEqual(gate.check_iso(std_v).hits, [])
            _write(os.path.join(std_iso, "NVIDIA-LICENSE.txt"), lic)
            self.assertIn("nvidia-license", {h[0] for h in gate.check_iso(std_v).hits})

    def test_gplsources_parsing_collection_and_hash_verification(self):
        import hashlib
        import io
        import lzma
        import tarfile
        import tempfile
        from nfua_iso import gplsources

        status_text = (
            "Package: bash\n"
            "Status: install ok installed\n"
            "Version: 5.2.21-2ubuntu4\n\n"
            "Package: libfoo1\n"
            "Status: install ok installed\n"
            "Source: foo (1.2-3)\n"
            "Version: 1.2-3+b1\n"
            "Built-Using: gcc-14 (= 14.2.0-1), glibc (= 2.41-1)\n\n"
            "Package: gone\n"
            "Status: deinstall ok config-files\n"
            "Version: 1.0\n\n"
        )
        parsed = gplsources.parse_dpkg_status(status_text)
        self.assertEqual([r["package"] for r in parsed], ["bash", "libfoo1"])
        self.assertEqual(parsed[0]["source"], "bash")
        self.assertEqual(parsed[0]["source_version"], "5.2.21-2ubuntu4")
        self.assertEqual(parsed[1]["source"], "foo")
        self.assertEqual(parsed[1]["source_version"], "1.2-3")
        self.assertEqual(parsed[1]["built_using"], [("gcc-14", "14.2.0-1"), ("glibc", "2.41-1")])

        dsc_bytes = b"Format: 3.0 (quilt)\nSource: foo\nVersion: 1.2-3\n"
        tar_bytes = b"fake-foo-source-tarball\n"
        gcc_dsc = b"Format: 3.0 (native)\nSource: gcc-14\nVersion: 14.2.0-1\n"
        sources_text = (
            "Package: foo\n"
            "Version: 1.2-3\n"
            "Directory: pool/main/f/foo\n"
            "Checksums-Sha256:\n"
            " %s %d foo_1.2-3.dsc\n"
            " %s %d foo_1.2.orig.tar.xz\n\n"
            "Package: gcc-14\n"
            "Version: 14.2.0-1\n"
            "Directory: pool/universe/g/gcc-14\n"
            "Checksums-Sha256:\n"
            " %s %d gcc-14_14.2.0-1.dsc\n\n"
        ) % (
            hashlib.sha256(dsc_bytes).hexdigest(), len(dsc_bytes),
            hashlib.sha256(tar_bytes).hexdigest(), len(tar_bytes),
            hashlib.sha256(gcc_dsc).hexdigest(), len(gcc_dsc),
        )
        idx = gplsources.parse_sources_index(sources_text, component="main", pocket="resolute", base_url="https://snap.invalid")
        self.assertIn(("foo", "1.2-3"), idx)
        self.assertIn(("gcc-14", "14.2.0-1"), idx)

        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            rootfs = os.path.join(d, "rootfs.tar")
            st_full = (
                "Package: nfua-release\n"
                "Status: install ok installed\n"
                "Version: 1.2\n\n"
                "Package: libfoo1\n"
                "Status: install ok installed\n"
                "Source: foo (1.2-3)\n"
                "Version: 1.2-3+b1\n"
                "Built-Using: gcc-14 (= 14.2.0-1)\n\n"
                "Package: firefox\n"
                "Status: install ok installed\n"
                "Version: 135.0~build1\n\n"
                "Package: nvidia-firmware-595-595.45.04\n"
                "Status: install ok installed\n"
                "Version: 595.45.04-0ubuntu1\n\n"
            ).encode("utf-8")
            with tarfile.open(rootfs, "w") as t:
                ti = tarfile.TarInfo("./var/lib/dpkg/status")
                ti.size = len(st_full)
                t.addfile(ti, io.BytesIO(st_full))

            v = {
                "variant": "unit-src",
                "suite": "resolute",
                "snapshot": "20261120T000000Z",
                "mirror": "https://snap.invalid/{snapshot}",
                "components": ["main"],
                "pockets": [""],
            }
            sources_xz = lzma.compress(sources_text.encode("utf-8"))
            blobs = {
                "https://snap.invalid/20261120T000000Z/dists/resolute/main/source/Sources.xz": sources_xz,
                "https://snap.invalid/20261120T000000Z/pool/main/f/foo/foo_1.2-3.dsc": dsc_bytes,
                "https://snap.invalid/20261120T000000Z/pool/main/f/foo/foo_1.2.orig.tar.xz": tar_bytes,
                "https://snap.invalid/20261120T000000Z/pool/universe/g/gcc-14/gcc-14_14.2.0-1.dsc": gcc_dsc,
            }
            calls = []

            def fake_fetch(url):
                calls.append(url)
                if url not in blobs:
                    raise runner.BuildError("unexpected URL: %s" % url)
                return blobs[url]

            out_dir = os.path.join(d, "sources")
            res = gplsources.collect(
                variants=[v], out_dir=out_dir, download=True, workers=2,
                fetch=fake_fetch, tar_path_fn=lambda _v: rootfs,
            )
            self.assertEqual(res["nfua"], 1)
            self.assertEqual(res["ubuntu"], 2)
            self.assertEqual(res["mozilla"], 1)
            self.assertEqual(res["proprietary"], 1)
            self.assertEqual(res["unresolved"], 0)
            self.assertTrue(os.path.isfile(os.path.join(out_dir, "nfua", "nfua-release_1.2.tar.gz")))
            self.assertTrue(os.path.isfile(os.path.join(out_dir, "ubuntu", "pool/main/f/foo/foo_1.2-3.dsc")))
            self.assertTrue(os.path.isfile(os.path.join(out_dir, "ubuntu", "pool/universe/g/gcc-14/gcc-14_14.2.0-1.dsc")))
            with open(os.path.join(out_dir, "gpl-sources-manifest.txt"), encoding="utf-8") as f:
                mtxt = f.read()
            self.assertIn("https://packages.mozilla.org", mtxt)
            self.assertIn("nvidia-firmware-595-595.45.04", mtxt)
            self.assertIn("built-using-by=libfoo1", mtxt)
            with open(os.path.join(out_dir, "SHA256SUMS"), encoding="utf-8") as f:
                sums = f.read()
            self.assertIn("nfua/nfua-release_1.2.tar.gz", sums)
            self.assertIn("ubuntu/pool/main/f/foo/foo_1.2.orig.tar.xz", sums)

            # Second run reuses cached verified files without re-downloading
            calls.clear()
            gplsources.collect(
                variants=[v], out_dir=out_dir, download=True, workers=2,
                fetch=fake_fetch, tar_path_fn=lambda _v: rootfs,
            )
            self.assertEqual(calls, [])

            # Hash mismatch must fail loudly
            bad_out = os.path.join(d, "sources-bad")
            bad_blobs = dict(blobs)
            bad_blobs["https://snap.invalid/20261120T000000Z/pool/main/f/foo/foo_1.2.orig.tar.xz"] = b"corrupted\n"
            with self.assertRaises(runner.BuildError) as ctx:
                gplsources.collect(
                    variants=[v], out_dir=bad_out, download=True, workers=2,
                    fetch=lambda u: bad_blobs[u], tar_path_fn=lambda _v: rootfs,
                )
            self.assertIn("mismatch", str(ctx.exception))

    def test_stale_iso_pruning_and_sequential_multivariant_release(self):
        import shutil
        import subprocess
        import tempfile
        import unittest.mock
        from nfua_iso import cli, release
        if not shutil.which("gpg"):
            self.skipTest("gpg missing")
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            gnupg = os.path.join(d, "gnupg")
            os.makedirs(gnupg, mode=0o700)
            env = {"PATH": runner.CLEAN_PATH, "GNUPGHOME": gnupg, "LC_ALL": "C.UTF-8"}
            batch = (
                "%no-protection\nKey-Type: eddsa\nKey-Curve: ed25519\nKey-Usage: sign\n"
                "Name-Real: NFUA OS Test Key\nName-Email: test@nfuaos.invalid\nExpire-Date: 0\n%commit\n"
            )
            subprocess.run(["gpg", "--batch", "--gen-key"], input=batch, text=True, env=env,
                           check=True, capture_output=True)

            out_dir = os.path.join(d, "out")
            os.makedirs(out_dir)
            stale_files = (
                "nfua-os-1.0-amd64.iso",
                "nfua-os-1.0-amd64.iso.asc",
                "nfua-os-1.0-amd64.iso.manifest",
                "nfua-os-nvidia-1.0-amd64.iso",
            )
            for n in stale_files:
                _write(os.path.join(out_dir, n), "stale\n")

            std_v = config.variant("standard")
            nv_v = config.variant("nvidia")
            std_iso = config.iso_name(std_v)
            nv_iso = config.iso_name(nv_v)

            # 1. Standard built first with stale 1.0 ISOs present
            _write(os.path.join(out_dir, std_iso), "std-beta1\n")
            _write(os.path.join(out_dir, std_iso + ".manifest"), "bash\t5.2\n")
            with unittest.mock.patch("nfua_iso.image.tar_path", return_value=os.path.join(d, "missing.tar")):
                cli._finalize_release(out_dir, fallback=[std_v], collect_sources=False, sign=True, gnupg_home=gnupg)

            for n in stale_files:
                self.assertFalse(os.path.exists(os.path.join(out_dir, n)), n)
            with open(os.path.join(out_dir, "SHA256SUMS"), encoding="utf-8") as f:
                sums1 = f.read()
            self.assertIn(std_iso, sums1)
            self.assertNotIn("1.0", sums1)
            with open(os.path.join(out_dir, "README.txt"), encoding="utf-8") as f:
                readme1 = f.read()
            self.assertIn(std_iso, readme1)
            self.assertNotIn(nv_iso, readme1)

            # 2. NVIDIA built sequentially afterward: BOTH standard and nvidia remain in SHA256SUMS, README.txt, and signatures
            _write(os.path.join(out_dir, nv_iso), "nv-beta1\n")
            _write(os.path.join(out_dir, nv_iso + ".manifest"), "bash\t5.2\n")
            with unittest.mock.patch("nfua_iso.image.tar_path", return_value=os.path.join(d, "missing.tar")):
                signed2 = cli._finalize_release(out_dir, fallback=[nv_v], collect_sources=False, sign=True, gnupg_home=gnupg)

            with open(os.path.join(out_dir, "SHA256SUMS"), encoding="utf-8") as f:
                sums2 = f.read()
            self.assertIn(std_iso, sums2)
            self.assertIn(nv_iso, sums2)
            self.assertNotIn("1.0", sums2)
            with open(os.path.join(out_dir, "README.txt"), encoding="utf-8") as f:
                readme2 = f.read()
            self.assertIn(std_iso, readme2)
            self.assertIn(nv_iso, readme2)
            self.assertIn(os.path.join(out_dir, std_iso + ".asc"), signed2)
            self.assertIn(os.path.join(out_dir, nv_iso + ".asc"), signed2)
            self.assertIn(os.path.join(out_dir, "SHA256SUMS.asc"), signed2)
            subprocess.run(["gpg", "--verify", os.path.join(out_dir, "SHA256SUMS.asc"),
                            os.path.join(out_dir, "SHA256SUMS")], env=env, check=True, capture_output=True)

            # Direct helper restriction check even without pruning
            _write(os.path.join(out_dir, "nfua-os-1.0-amd64.iso"), "stale\n")
            iso._sha256sums(out_dir, names=[std_iso, nv_iso])
            with open(os.path.join(out_dir, "SHA256SUMS"), encoding="utf-8") as f:
                sums3 = f.read()
            self.assertNotIn("nfua-os-1.0-amd64.iso", sums3)
            self.assertIn(std_iso, sums3)
            self.assertIn(nv_iso, sums3)

    def test_gplsources_archive_fallback_and_fast_fail_404(self):
        import email.message
        import hashlib
        import http.client
        import io
        import tempfile
        import unittest.mock
        import urllib.error
        from nfua_iso import gplsources

        payload = b"upstream source tarball bytes\n"
        sha = hashlib.sha256(payload).hexdigest()
        size = len(payload)
        entry_snap = {
            "base_url": "https://snapshot.ubuntu.com/ubuntu/20261120T000000Z",
            "directory": "pool/main/b/base-files",
            "files": [("base-files_14ubuntu6.3.tar.xz", size, sha)],
        }
        entry_custom = {
            "base_url": "https://snap.invalid/20261120T000000Z",
            "directory": "pool/main/b/base-files",
            "files": [("base-files_14ubuntu6.3.tar.xz", size, sha)],
        }
        self.assertEqual(
            gplsources._pool_candidate_urls(entry_snap, "base-files_14ubuntu6.3.tar.xz"),
            [
                "http://archive.ubuntu.com/ubuntu/pool/main/b/base-files/base-files_14ubuntu6.3.tar.xz",
                "https://snapshot.ubuntu.com/ubuntu/20261120T000000Z/pool/main/b/base-files/base-files_14ubuntu6.3.tar.xz",
            ],
        )
        self.assertEqual(
            gplsources._pool_candidate_urls(entry_custom, "base-files_14ubuntu6.3.tar.xz"),
            ["https://snap.invalid/20261120T000000Z/pool/main/b/base-files/base-files_14ubuntu6.3.tar.xz"],
        )

        # 1. archive.ubuntu.com succeeds on first try -> snapshot is not even contacted
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            seen = []

            def ok_fetch(url):
                seen.append(url)
                return payload

            gplsources.download_ubuntu_sources([entry_snap], d, fetch=ok_fetch, workers=1)
            self.assertEqual(seen, ["http://archive.ubuntu.com/ubuntu/pool/main/b/base-files/base-files_14ubuntu6.3.tar.xz"])
            self.assertTrue(os.path.isfile(os.path.join(d, "pool/main/b/base-files/base-files_14ubuntu6.3.tar.xz")))

        # 2. archive.ubuntu.com raises BuildError (e.g. 404) -> falls back to snapshot
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            seen = []

            def fallback_err(url):
                seen.append(url)
                if "archive.ubuntu.com" in url:
                    raise runner.BuildError("404")
                return payload

            gplsources.download_ubuntu_sources([entry_snap], d, fetch=fallback_err, workers=1)
            self.assertEqual(len(seen), 2)
            self.assertIn("archive.ubuntu.com", seen[0])
            self.assertIn("snapshot.ubuntu.com", seen[1])

        # 3. archive.ubuntu.com returns mismatched bytes -> falls back to snapshot
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            seen = []

            def fallback_hash(url):
                seen.append(url)
                if "archive.ubuntu.com" in url:
                    return b"wrong"
                return payload

            gplsources.download_ubuntu_sources([entry_snap], d, fetch=fallback_hash, workers=1)
            self.assertEqual(len(seen), 2)
            with open(os.path.join(d, "pool/main/b/base-files/base-files_14ubuntu6.3.tar.xz"), "rb") as f:
                self.assertEqual(f.read(), payload)

        # 4. fetch_url fails fast on HTTP 404 (1 attempt, no sleep) and retries on HTTP 503
        attempts_404 = 0

        def open_404(req, timeout=120):
            nonlocal attempts_404
            attempts_404 += 1
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", email.message.Message(), io.BytesIO(b""))

        with unittest.mock.patch("urllib.request.urlopen", side_effect=open_404), \
             unittest.mock.patch("time.sleep") as mock_sleep:
            with self.assertRaises(runner.BuildError):
                gplsources.fetch_url("https://example.invalid/404", retries=5)
            self.assertEqual(attempts_404, 1)
            mock_sleep.assert_not_called()

        attempts_503 = 0

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b"ok"

        def open_503_then_ok(req, timeout=120):
            nonlocal attempts_503
            attempts_503 += 1
            if attempts_503 < 3:
                raise urllib.error.HTTPError(req.full_url, 503, "Service Unavailable", email.message.Message(), io.BytesIO(b""))
            return _FakeResp()

        with unittest.mock.patch("urllib.request.urlopen", side_effect=open_503_then_ok), \
             unittest.mock.patch("time.sleep") as mock_sleep:
            got = gplsources.fetch_url("https://example.invalid/503", retries=5)
            self.assertEqual(got, b"ok")
            self.assertEqual(attempts_503, 3)
            self.assertEqual(mock_sleep.call_count, 2)

        # 5. IncompleteRead during resp.read() retries and raises BuildError if persistent,
        #    and Unicode Retry-After header falls back safely to exponential backoff
        hdrs_uni = email.message.Message()
        hdrs_uni["Retry-After"] = "\xb2"
        attempts_inc = 0

        class _TruncResp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                raise http.client.IncompleteRead(b"partial", 10)

        def open_503_uni_then_trunc(req, timeout=120):
            nonlocal attempts_inc
            attempts_inc += 1
            if attempts_inc == 1:
                raise urllib.error.HTTPError(req.full_url, 503, "Service Unavailable", hdrs_uni, io.BytesIO(b""))
            return _TruncResp()

        with unittest.mock.patch("urllib.request.urlopen", side_effect=open_503_uni_then_trunc), \
             unittest.mock.patch("time.sleep") as mock_sleep:
            with self.assertRaises(runner.BuildError):
                gplsources.fetch_url("https://example.invalid/trunc", retries=3)
            self.assertEqual(attempts_inc, 3)
            self.assertEqual(mock_sleep.call_count, 2)


class Beta1FinalHardeningTests(unittest.TestCase):
    """Final Beta 1 security, APT repo, sanitized source tarball, and hardening tests."""

    def test_apt_repo_key_export_and_full_sha256sums(self):
        import shutil
        import subprocess
        import tempfile
        from nfua_iso import iso, release
        if not shutil.which("gpg"):
            self.skipTest("gpg missing")
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            gnupg = os.path.join(d, "gnupg")
            os.makedirs(gnupg, mode=0o700)
            env = {"PATH": runner.CLEAN_PATH, "GNUPGHOME": gnupg, "LC_ALL": "C.UTF-8"}
            batch = (
                "%no-protection\nKey-Type: eddsa\nKey-Curve: ed25519\nKey-Usage: cert\n"
                "Subkey-Type: eddsa\nSubkey-Curve: ed25519\nSubkey-Usage: sign\n"
                "Name-Real: NFUA OS Archive Signing Key\nName-Email: hinoobfromua@gmail.com\n"
                "Expire-Date: 0\n%commit\n"
            )
            subprocess.run(["gpg", "--batch", "--gen-key"], input=batch, text=True, env=env,
                           check=True, capture_output=True)
            debs_dir = os.path.join(d, "debs")
            os.makedirs(debs_dir)
            kr_deb = debs.build("nfua-keyring", debs_dir)
            rel_deb = debs.build("nfua-release", debs_dir)
            self.assertTrue(os.path.isfile(kr_deb) and os.path.isfile(rel_deb))

            out_dir = os.path.join(d, "out")
            os.makedirs(out_dir)
            key_asc = release.export_public_key(out_dir, gnupg_home=gnupg)
            with open(key_asc, "rb") as f:
                self.assertNotIn(b".invalid", f.read().lower())

            apt_dir = os.path.join(out_dir, "apt")
            release.build_apt_repo(debs_dir, apt_dir, gnupg_home=gnupg, sign=True)
            rel_path = os.path.join(apt_dir, "dists/resolute/Release")
            with open(rel_path, encoding="utf-8") as f:
                rtxt = f.read()
            self.assertIn("Origin: NFUA OS\n", rtxt)
            self.assertIn("Architectures: amd64\n", rtxt)
            self.assertIn("Valid-Until:", rtxt)
            self.assertIn("main/binary-amd64/Packages.xz", rtxt)
            self.assertTrue(os.path.isfile(os.path.join(apt_dir, "dists/resolute/main/binary-amd64/Packages.gz")))

            verify_home = os.path.join(d, "verify-gpg")
            os.makedirs(verify_home, mode=0o700)
            venv = {"PATH": runner.CLEAN_PATH, "GNUPGHOME": verify_home, "LC_ALL": "C.UTF-8"}
            subprocess.run(["gpg", "--batch", "--import", key_asc], env=venv, check=True, capture_output=True)
            subprocess.run(["gpg", "--verify", os.path.join(apt_dir, "dists/resolute/InRelease")], env=venv, check=True, capture_output=True)
            subprocess.run(["gpg", "--verify", os.path.join(apt_dir, "dists/resolute/Release.gpg"), rel_path], env=venv, check=True, capture_output=True)

            release.write_docs(out_dir, version="beta1")
            iso._sha256sums(out_dir)
            release.sign_release(out_dir, gnupg_home=gnupg, names=[])
            with open(os.path.join(out_dir, "SHA256SUMS"), encoding="utf-8") as f:
                sums = f.read()
            for expect in ("NFUA-RELEASE-KEY.asc", "README.txt", "GPL-SOURCE-OFFER.txt"):
                self.assertIn(expect, sums)
            subprocess.run(["gpg", "--verify", os.path.join(out_dir, "SHA256SUMS.asc"),
                            os.path.join(out_dir, "SHA256SUMS")], env=venv, check=True, capture_output=True)

    def test_finish_step_restore_mount_and_initrd_perms_and_apt_mark(self):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory(prefix="calamares-root-", dir="/tmp") as d:
            root = d
            os.makedirs(os.path.join(root, "etc"))
            os.makedirs(os.path.join(root, "boot"))
            os.makedirs(os.path.join(root, "var/lib/nfua-restore/snapshots"), mode=0o755)
            fstab = (
                "UUID=1111 / btrfs subvol=/@,defaults,noatime 0 0\n"
                "UUID=1111 /var/lib/nfua-restore/snapshots btrfs subvol=/@restore,defaults,noatime,compress=zstd:1 0 0\n"
            )
            _write(os.path.join(root, "etc/fstab"), fstab)
            initrd = os.path.join(root, "boot/initrd.img-7.0.0-44-generic")
            _write(initrd, "initrd\n")
            os.chmod(initrd, 0o644)
            step = os.path.join(LIVE, "usr/libexec/nfua-live/install-step")
            sys_empty = os.path.join(d, "sys")
            os.makedirs(sys_empty)
            r = subprocess.run(["sh", step, "finish", root],
                               env={"PATH": "/usr/bin:/bin", "NFUA_INSTALL_SYS": sys_empty},
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(root, "etc/fstab")) as f:
                got = f.read()
            self.assertIn("subvol=@restore,defaults,noatime,compress=zstd:1,nosuid,nodev", got)
            self.assertEqual(os.stat(os.path.join(root, "var/lib/nfua-restore/snapshots")).st_mode & 0o777, 0o700)
            self.assertEqual(os.stat(initrd).st_mode & 0o777, 0o600)

        # Desktop Recommends split + 85-apt-mark.sh + GRUB_RECORDFAIL_TIMEOUT + firefox pin + nfua-umask.conf
        rec = set(config.package_list("nfua-os-desktop-recommends", folder="meta"))
        meta = set(config.package_list("nfua-os-desktop", folder="meta"))
        self.assertEqual(rec, {"nfua-calc", "nfua-paint", "nfua-sticky", "nfua-voice", "nfua-dictate"})
        self.assertEqual(rec & meta, set())
        self.assertTrue(rec <= set(config.package_list("nfua")))
        self.assertTrue(os.access(os.path.join(paths.CONFIG, "hooks/85-apt-mark.sh"), os.X_OK))
        with open(os.path.join(paths.CONFIG, "files/common/etc/default/grub.d/50-nfua.cfg")) as f:
            self.assertIn("GRUB_RECORDFAIL_TIMEOUT=3", f.read())
        with open(os.path.join(paths.CONFIG, "files/common/etc/initramfs-tools/conf.d/nfua-umask.conf")) as f:
            self.assertIn("UMASK=0077", f.read())
        with open(os.path.join(paths.CONFIG, "hooks/20-firefox.sh")) as f:
            ff = f.read()
            self.assertIn("Package: firefox firefox-*", ff)
            self.assertIn("Pin-Priority: 990", ff)
        with open(os.path.join(paths.CONFIG, "hooks/26-services-off.sh")) as f:
            s26 = f.read()
            for u in ("cups-browsed.service", "apt-daily.timer", "apt-daily-upgrade.timer", "fwupd-refresh.timer", "mount.cifs", "ubuntu/dkms/zfs"):
                self.assertIn(u, s26)
        with open(os.path.join(paths.CONFIG, "hooks/95-clean.sh")) as f:
            s95 = f.read()
            self.assertIn("99mmdebstrap", s95)
            self.assertIn("ubuntu/dkms/zfs", s95)

    def test_gplsources_static_built_using_launchpad_arm64_and_tarball_filter(self):
        import hashlib
        import io
        import subprocess
        import tarfile
        import tempfile
        from nfua_iso import gplsources

        parsed = gplsources.parse_dpkg_status(
            "Package: micro\nStatus: install ok installed\nVersion: 2.0.15-2\n"
            "Static-Built-Using: golang-1.25 (= 1.25.0-0ubuntu1)\n\n"
        )
        self.assertEqual(parsed[0]["built_using"], [("golang-1.25", "1.25.0-0ubuntu1")])

        lp_tar = b"fake-lp-tar\n"
        lp_dsc = (
            "Format: 3.0 (quilt)\nSource: golang-1.25\nVersion: 1.25.0-0ubuntu1\n"
            "Checksums-Sha256:\n %s %d golang-1.25_1.25.0.orig.tar.gz\n"
            % (hashlib.sha256(lp_tar).hexdigest(), len(lp_tar))
        ).encode()
        lp_urls = {
            "https://launchpad.net/ubuntu/+archive/primary/+sourcefiles/golang-1.25/1.25.0-0ubuntu1/golang-1.25_1.25.0-0ubuntu1.dsc": lp_dsc,
        }
        entry = gplsources.resolve_launchpad_source("golang-1.25", "1.25.0-0ubuntu1", fetch=lambda u: lp_urls[u])
        self.assertIsNotNone(entry)
        self.assertEqual(gplsources._pool_candidate_urls(entry, "golang-1.25_1.25.0.orig.tar.gz"),
                         ["https://launchpad.net/ubuntu/+archive/primary/+sourcefiles/golang-1.25/1.25.0-0ubuntu1/golang-1.25_1.25.0.orig.tar.gz"])

        # Tarball filtering & verify_nfua_tarballs gate
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            nfua_dir = os.path.join(d, "nfua")
            os.makedirs(nfua_dir)
            recs = gplsources.archive_nfua_sources({"nfua-keyring": "1.1", "linux-gamecapture": "1.0.0", "nfua-photoviewer": "0"}, nfua_dir, verify=True)
            self.assertEqual(len(recs), 3)
            with tarfile.open(os.path.join(nfua_dir, "nfua-keyring_1.1.tar.gz"), "r:gz") as tf:
                names = [m.name for m in tf]
            self.assertIn("nfua-keyring-1.1/LICENSE", names)
            self.assertIn("nfua-keyring-1.1/copyright", names)

            # _should_keep_nfua_rel strips non-shipped dev artifacts
            for dropped in ("design/mockup.png", "shots/main.png", "tests/golden/img.png", "tests/shots-run/a.png",
                            "tests/fixtures/thispc/lsblk.json", "docs/screen.png", ".gitignore", ".gitattributes",
                            ".github/workflows/ci.yml", "CLAU" + "DE.md", "HISTORY.md",
                            "ERROR-HANDLER-CHAT.md", "FOO_HANDOVER.md", "DESIGN.md", "docs/DESIGN.md",
                            "DESIGN-disable.md", "SETTINGS-MAP.md", "ADOPTION.md", "DIFFERENCES.md",
                            "SURVEY.md", "PROVENANCE.md", "nfua_common/data/brand-banned.txt"):
                self.assertFalse(gplsources._should_keep_nfua_rel(dropped, ()), dropped)
            self.assertTrue(gplsources._should_keep_nfua_rel("README.md", ()))
            self.assertTrue(gplsources._should_keep_nfua_rel("packaging/package.toml", ()))

            # verify_nfua_tarballs rejects leaked DESIGN.md / PROVENANCE.md / DESIGN-disable.md
            import io as _io
            for bad_name in ("DESIGN.md", "docs/DESIGN.md", "PROVENANCE.md", "DESIGN-disable.md", "SETTINGS-MAP.md"):
                bad_dir = os.path.join(d, "bad-" + bad_name.replace("/", "_"))
                os.makedirs(bad_dir, exist_ok=True)
                bad_tar = os.path.join(bad_dir, "nfua-test_1.0.tar.gz")
                with tarfile.open(bad_tar, "w:gz") as tf:
                    root_n = "nfua-test-1.0"
                    for fn, payload in (("copyright", b"Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/\n"),
                                        ("LICENSE", b"Unlicense\n"),
                                        (bad_name, b"# dev note\n")):
                        info = tarfile.TarInfo(f"{root_n}/{fn}")
                        info.size = len(payload)
                        tf.addfile(info, _io.BytesIO(payload))
                with self.assertRaises(runner.BuildError, msg=bad_name):
                    gplsources.verify_nfua_tarballs(bad_dir, check_brand=False)


class WaveB3Tests(unittest.TestCase):
    """Wave B3 hardening checks: Calamares thresholds/emblem/QMP, live zram, guest agents/amdgpu,
    breaks/triggers/systemd daemon-reload/overlap gate, multi-version apt retention & SHA check,
    ~beta1.3 ordering, PAM keyring gate, and preserved nfuaos.sources Enabled: yes."""

    def setUp(self):
        import tempfile
        self.apps_tmp = tempfile.TemporaryDirectory(prefix="nfua-iso-b3-", dir=paths.build_dir())
        self.apps = self.apps_tmp.name
        self._old_apps = os.environ.get("NFUA_ISO_APPS")
        os.environ["NFUA_ISO_APPS"] = self.apps

    def tearDown(self):
        if self._old_apps is None:
            os.environ.pop("NFUA_ISO_APPS", None)
        else:
            os.environ["NFUA_ISO_APPS"] = self._old_apps
        self.apps_tmp.cleanup()

    def _standin(self):
        return _standin_tree(self)

    def _repo(self, name="nfua-b3demo", toml=K2_GOOD, extra=None):
        files = {
            "LICENSE": UNLICENSE,
            "install.py": K1_INSTALL,
            "helper.py": "WORD = 'demo'\n",
            "mode": "\n",
            "run.py": "__version__ = \"1.0\"\n",
            "packaging/package.toml": toml,
            "tests/test_x.py": "x = 1\n",
            "README.md": "# demo\n",
        }
        files.update(extra or {})
        import shutil
        shutil.rmtree(os.path.join(self.apps, name), ignore_errors=True)
        commit = _git_repo(self.apps, name, files)
        return {
            "name": name, "package": name, "commit": commit, "stage": "install",
            "dest": "", "subdir": "", "parts": [], "exclude": ["tests"], "needs": {}, "session": False,
        }

    def test_calamares_thresholds_emblem_and_live_zram(self):
        w = _yaml(os.path.join(CAL, "modules", "welcome.conf"))
        self.assertEqual(w["requirements"]["requiredStorage"], 18)
        self.assertEqual(w["requirements"]["requiredRam"], 2.8)
        p = _yaml(os.path.join(CAL, "modules", "partition.conf"))
        self.assertEqual(p["efi"]["minimumSize"], "96MiB")
        self.assertEqual(p["efi"]["recommendedSize"], "512MiB")
        self.assertEqual(p["initialPartitioningChoice"], "none")
        b = _yaml(os.path.join(CAL, "branding", "nfua", "branding.desc"))
        emblem = os.path.join(CAL, "branding", "nfua", "nfua-emblem.svg")
        self.assertTrue(os.path.isfile(emblem))
        for k in ("productLogo", "productIcon", "productWelcome"):
            self.assertEqual(b["images"][k], "/etc/calamares/branding/nfua/nfua-emblem.svg")
            self.assertNotIn("Adwaita", b["images"][k])
        zram_p = os.path.join(LIVE, "etc", "systemd", "zram-generator.conf")
        self.assertTrue(os.path.isfile(zram_p))
        with open(zram_p, encoding="utf-8") as f:
            ztxt = f.read()
        self.assertIn("zram-size = min(ram / 2, 4096)", ztxt)
        self.assertIn("compression-algorithm = zstd", ztxt)
        import tempfile
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as out:
            for dname in ("nfua-calamares-settings", "nfua-keyring", "nfua-live",
                          "nfua-os-desktop", "nfua-os-nvidia", "nfua-release"):
                deb = debs.build(dname, out)
                self.assertEqual(debs.lint(deb), [], dname)
                self.assertIn("_26.04~beta1.3_", os.path.basename(deb))
        # Verify dpkg --compare-versions handles upgrade/downgrade vs older 1.x and prior beta versions cleanly
        import subprocess
        for older in ("1.0", "1.1", "1.5", "26.04~beta1.1", "26.04~beta1.2"):
            self.assertEqual(subprocess.call(["dpkg", "--compare-versions", "26.04~beta1.3", "gt", older]), 0)
        self.assertEqual(subprocess.call(["dpkg", "--compare-versions", "26.04~beta1.3", "lt", "26.04"]), 0)
        # Preserve HQ override on nfuaos.sources
        with open(os.path.join(RELEASE, "usr/share/nfua-release/etc/apt/sources.list.d/nfuaos.sources")) as f:
            self.assertIn("Enabled: yes", f.read())

    def test_guest_agents_and_amdgpu_xorg_conf(self):
        desk = set(config.package_list("desktop"))
        for pkg in ("xserver-xorg-video-amdgpu", "xserver-xorg-video-qxl", "xserver-xorg-video-vmware",
                    "spice-vdagent", "qemu-guest-agent", "open-vm-tools-desktop"):
            self.assertIn(pkg, desk)
        amdgpu_cfg = os.path.join(REPO, "debs", "nfua-os-desktop", "usr/share/X11/xorg.conf.d/20-nfua-amdgpu.conf")
        self.assertTrue(os.path.isfile(amdgpu_cfg))
        with open(amdgpu_cfg, encoding="utf-8") as f:
            txt = f.read()
        self.assertIn('MatchDriver "amdgpu"', txt)
        self.assertIn('"TearFree" "true"', txt)
        self.assertIn('"VariableRefresh" "true"', txt)

    def test_breaks_triggers_mode_0644_systemd_reload_and_overlap_gate(self):
        import subprocess
        import tarfile
        import tempfile
        from nfua_iso import packages, pkgtoml
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as out:
            src = os.path.join(out, "frag")
            os.makedirs(src)
            _write(os.path.join(src, "package.toml"), K2_GOOD + 'breaks = ["nfua-old (<< 2.0)"]\n')
            _write(os.path.join(src, "triggers"), "interest-noawait /usr/share/nfua/icons\n")
            frags = pkgtoml.fragments(src)
            self.assertIn("triggers", frags)
            _write(os.path.join(src, "triggers"), "#!/bin/sh\ninterest-noawait /usr/share/nfua/icons\n")
            with self.assertRaises(pkgtoml.PackageTomlError):
                pkgtoml.fragments(src)
            _write(os.path.join(src, "triggers"), "bogus-directive /x\n")
            with self.assertRaises(pkgtoml.PackageTomlError):
                pkgtoml.fragments(src)

        install_units = (
            "import os, sys\n"
            "dest = sys.argv[sys.argv.index('--destdir') + 1]\n"
            "for p in ('usr/lib/systemd/system/nfua-b3demo.service', 'usr/lib/systemd/user/nfua-b3demo.service'):\n"
            "    fp = os.path.join(dest, p)\n"
            "    os.makedirs(os.path.dirname(fp), exist_ok=True)\n"
            "    open(fp, 'w').write('[Unit]\\nDescription=demo\\n')\n"
        )
        toml_bt = (
            K2_GOOD.replace('name = "nfua-demo"', 'name = "nfua-b3demo"')
            .replace('recommends = ["nfua-explorer"]',
                     'recommends = ["nfua-explorer"]\nbreaks = ["nfua-legacy (<< 2.0)"]\nreplaces = ["nfua-legacy (<< 2.0)"]')
        )
        r1 = self._repo("nfua-b3demo", toml=toml_bt, extra={
            "install.py": install_units,
            "packaging/triggers": "interest-noawait /usr/share/nfua/hooks\n",
        })
        tree, binds = self._standin()
        sources.export(r1)
        out_pkgs = paths.folder("pkgs-b3-test")
        import shutil
        shutil.rmtree(out_pkgs, ignore_errors=True)
        os.makedirs(out_pkgs)
        (_r, _cfg, deb1), = packages.build_all(None, [r1], out_pkgs, tree=tree, extra_binds=binds)
        self.assertEqual(debs.lint(deb1), [])
        raw = subprocess.run(["dpkg-deb", "-f", deb1], capture_output=True, text=True, check=True).stdout
        ctl = debs.control(raw)
        self.assertEqual(ctl["Breaks"], "nfua-legacy (<< 2.0)")
        self.assertEqual(ctl["Replaces"], "nfua-legacy (<< 2.0)")
        ctrl_tar = subprocess.run(["dpkg-deb", "--ctrl-tarfile", deb1], capture_output=True, check=True).stdout
        import io
        with tarfile.open(fileobj=io.BytesIO(ctrl_tar), mode="r:*") as tf:
            tinfo = tf.getmember("triggers") if "triggers" in tf.getnames() else tf.getmember("./triggers")
            self.assertEqual(tinfo.mode & 0o777, 0o644)
            tbody = tf.extractfile(tinfo).read().decode("utf-8")
            self.assertEqual(tbody, "interest-noawait /usr/share/nfua/hooks\n")
            self.assertFalse(tbody.startswith("#!"))
            pinfo = tf.getmember("postinst") if "postinst" in tf.getnames() else tf.getmember("./postinst")
            pbody = tf.extractfile(pinfo).read().decode("utf-8")
            self.assertIn("systemctl --system daemon-reload", pbody)
            self.assertIn('systemctl --machine="${u##*/}@.host" --user daemon-reload', pbody)
            exec_lines = "\n".join(l for l in pbody.splitlines() if not l.lstrip().startswith("#"))
            self.assertNotIn("DISPLAY", exec_lines)

        # Missing Breaks+Replaces when moving a path across packages in prev_manifest must fail
        self.assertEqual(packages._rel_targets("nfua-old(<< 2.0), nfua-alt:amd64 (>= 1.0)"), {"nfua-old", "nfua-alt"})
        with self.assertRaises(runner.BuildError):
            packages.check_file_overlaps(
                [deb1],
                prev_manifest={"usr/lib/systemd/system/nfua-b3demo.service": "nfua-other"},
            )
        # debs.lint() rejects DEBIAN/triggers when mode != 0o644 (e.g. executable 0o755)
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as ld:
            st = os.path.join(ld, "st")
            subprocess.run(["dpkg-deb", "-R", deb1, st], check=True, capture_output=True)
            os.chmod(os.path.join(st, "DEBIAN", "triggers"), 0o755)
            bad_deb = os.path.join(ld, "bad-0755.deb")
            subprocess.run(["dpkg-deb", "--root-owner-group", "-b", st, bad_deb], check=True, capture_output=True)
            self.assertTrue(any("triggers: must be mode 0644" in p for p in debs.lint(bad_deb)))
        # Overlap between two repos in the same build_all run must fail
        r2 = self._repo(
            "nfua-b3dup",
            toml=K2_GOOD.replace('name = "nfua-demo"', 'name = "nfua-b3dup"'),
            extra={"install.py": install_units},
        )
        r2["name"] = "nfua-b3dup"
        sources.export(r2)
        with self.assertRaises(runner.BuildError) as err:
            packages.build_all(None, [r1, r2], out_pkgs, tree=tree, extra_binds=binds)
        self.assertIn("file overlap", str(err.exception))

    def test_apt_repo_retains_prior_version_and_forbids_sha_mismatch(self):
        import subprocess
        import tempfile
        from nfua_iso import localrepo, release
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            debs_v1 = os.path.join(d, "v1")
            debs_v2 = os.path.join(d, "v2")
            apt_dir = os.path.join(d, "apt")
            os.makedirs(debs_v1)
            os.makedirs(debs_v2)

            def make_deb(dest, pkg, ver, payload):
                st = os.path.join(d, f"stage-{pkg}-{ver}-{payload}")
                os.makedirs(os.path.join(st, "DEBIAN"), exist_ok=True)
                os.makedirs(os.path.join(st, "usr/share/doc", pkg), exist_ok=True)
                _write(os.path.join(st, "usr/share/doc", pkg, "note.txt"), payload + "\n")
                _write(os.path.join(st, "DEBIAN/control"),
                       f"Package: {pkg}\nVersion: {ver}\nArchitecture: all\n"
                       "Maintainer: NFUA OS <hinoobfromua@gmail.com>\nDescription: test pkg\n")
                out_deb = os.path.join(dest, f"{pkg}_{ver}_all.deb")
                subprocess.run(["dpkg-deb", "--root-owner-group", "-b", st, out_deb], check=True, capture_output=True)
                return out_deb

            make_deb(debs_v1, "nfua-retdemo", "1.0", "one")
            release.build_apt_repo(debs_v1, apt_dir, sign=False)
            make_deb(debs_v2, "nfua-retdemo", "2.0", "two")
            release.build_apt_repo(debs_v2, apt_dir, sign=False)
            idx_p = os.path.join(apt_dir, "dists/resolute/main/binary-amd64/Packages")
            with open(idx_p, encoding="utf-8") as f:
                stanzas = [debs.control(b) for b in f.read().split("\n\n") if b.strip()]
            vers = [s["Version"] for s in stanzas if s["Package"] == "nfua-retdemo"]
            self.assertEqual(set(vers), {"2.0", "1.0"})

            # Reject reusing an existing (package, version) with different SHA-256
            debs_bad = os.path.join(d, "bad")
            os.makedirs(debs_bad)
            make_deb(debs_bad, "nfua-retdemo", "2.0", "tampered")
            with self.assertRaises(runner.BuildError) as e:
                release.build_apt_repo(debs_bad, apt_dir, sign=False)
            self.assertIn("different SHA-256", str(e.exception))
            self.assertEqual(release._cmp_deb_version("0:1.0", "1.0"), 0)
            self.assertEqual(release._cmp_deb_version("1.0", "0:1.0"), 0)

    def test_gate_pam_keyring_and_qmp_click_flag(self):
        import subprocess
        self.assertTrue(gate._valid_live_zram("# live\n[zram0]\nzram-size = min(ram / 2, 4096)\ncompression-algorithm = zstd\n"))
        self.assertFalse(gate._valid_live_zram("# zram-size = min(ram / 2, 4096)\n# compression-algorithm = zstd\n"))
        self.assertFalse(gate._valid_live_zram("[zram0]\nzram-size = min(ram / 2, 4096)\ncompression-algorithm = zstd\nzram-size = 16384\n"))
        self.assertEqual(
            gate.pam_keyring_problems(
                {"libpam-gnome-keyring"},
                b"-auth optional pam_gnome_keyring.so\n-session optional pam_gnome_keyring.so auto_start\n",
            ),
            [],
        )
        self.assertEqual(len(gate.pam_keyring_problems(set(), b"auth optional pam_gnome_keyring.so\n")), 2)
        with open(os.path.join(REPO, "tests", "install.sh"), encoding="utf-8") as f:
            inst_sh = f.read()
        self.assertIn("--disk-gb", inst_sh)
        self.assertIn("--click 120:655,331", inst_sh)
        r = subprocess.run([os.path.join(REPO, "nfua-iso"), "qemu", "--help"], capture_output=True, text=True, check=True)
        self.assertIn("--click", r.stdout)
        self.assertIn("--iso", r.stdout)
        self.assertIn("--net", r.stdout)

    def test_wave_e_upgrade_gate_session_start_and_pins(self):
        import subprocess
        import tempfile
        import unittest.mock
        from nfua_iso import qemu

        # 1. Zero __pycache__ under debs/
        debs_root = os.path.join(REPO, "debs")
        pycaches = [os.path.join(d, n) for d, dirs, _fs in os.walk(debs_root) for n in dirs if n == "__pycache__"]
        self.assertEqual(pycaches, [], f"unexpected __pycache__ in debs/: {pycaches}")

        # 2. session-start nfua.test= regex matches word-start only
        ss = os.path.join(LIVE, "usr", "libexec", "nfua-live", "session-start")
        with open(ss, encoding="utf-8") as f:
            ss_text = f.read()
        self.assertIn("grep -qE '(^|[[:space:]])nfua\\.test=' /proc/cmdline", ss_text)
        rx = r"(^|[[:space:]])nfua\.test="
        for cmdline, want in (
            ("boot=casper nfua.test=install quiet", 0),
            ("nfua.test=inspect boot=casper", 0),
            ("boot=casper foo_nfua.test=1", 1),
            ("boot=casper quiet", 1),
        ):
            rc = subprocess.run(["grep", "-qE", rx], input=cmdline, text=True).returncode
            self.assertEqual(rc, want, cmdline)

        # 3. upgrade-beta1.1-to-1.2.sh executable, valid sh syntax, and required assertions
        up_sh = os.path.join(REPO, "tests", "upgrade-beta1.1-to-1.2.sh")
        self.assertTrue(os.access(up_sh, os.X_OK), "upgrade-beta1.1-to-1.2.sh must be executable")
        subprocess.run(["sh", "-n", up_sh], check=True)
        with open(up_sh, encoding="utf-8") as f:
            up_text = f.read()
        for tok in ("--iso", "--apt-dir", "--disk-gb", "--reuse-disk", "10.0.2.2:",
                    "nfua-osd", "nfua-os-desktop", "nfua-release", "python3-nfua-common",
                    "Enabled: yes", "0:0:755"):
            self.assertIn(tok, up_text)

        # 4. qemu.boot supports custom iso= and net="user"
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            fake_iso = os.path.join(d, "beta1.1.iso")
            open(fake_iso, "wb").close()
            captured = {}

            class FakeProc:
                returncode = 0
                pid = 999999

                def poll(self):
                    return None

                def wait(self, timeout=None):
                    return 0

            class FakeQMP:
                def __init__(self, path, proc=None):
                    pass

                def cmd(self, name, **args):
                    if name == "screendump":
                        open(args["filename"], "wb").close()
                    return {"return": {}}

                def close(self):
                    pass

            def fake_popen(args, **kw):
                captured["args"] = args
                ser = args[args.index("-serial") + 1].removeprefix("file:")
                with open(ser, "wb"):
                    pass
                return FakeProc()

            with unittest.mock.patch.object(qemu.subprocess, "Popen", side_effect=fake_popen), \
                 unittest.mock.patch.object(qemu, "QMP", FakeQMP), \
                 unittest.mock.patch.object(qemu, "_wait_until"):
                res = qemu.boot(config.variant("standard"), firmware="bios", name="unit-net-test",
                                iso=fake_iso, net="user", shots=[1], seconds=2)
            self.assertTrue(res["ok"])
            self.assertIn("user,model=virtio-net-pci", captured["args"])
            self.assertTrue(any(fake_iso in a for a in captured["args"]))

        # 5. Pinned commits in config/repos.toml exist in sibling checkouts (when present)
        for r in sources.repos():
            try:
                repo_dir = sources.repo_dir(r["name"])
            except runner.BuildError:
                continue
            chk = subprocess.run(["git", "-C", repo_dir, "cat-file", "-t", r["commit"]],
                                 capture_output=True, text=True)
            self.assertEqual(chk.returncode, 0, f"{r['name']}: missing pinned commit {r['commit']}")
            self.assertEqual(chk.stdout.strip(), "commit")



class Beta13Wave1(unittest.TestCase):
    """Beta 1.3 Wave 1 (R38, R19, R27, R29, R30, R31, R32, R33, R34)."""

    def test_r38_nfua_emblem_svg_brand_rule_1(self):
        import xml.etree.ElementTree as ET
        emblem = os.path.join(CAL, "branding", "nfua", "nfua-emblem.svg")
        svgs = []
        for root_dir in (os.path.join(REPO, "debs"), paths.CONFIG):
            for dirpath, _dirs, files in os.walk(root_dir):
                for fn in sorted(files):
                    if fn.endswith(".svg"):
                        svgs.append(os.path.join(dirpath, fn))
        self.assertIn(emblem, svgs)
        for svg_path in svgs:
            with open(svg_path, encoding="utf-8") as f:
                raw = f.read()
            self.assertNotIn("rx=", raw.lower(), svg_path)
            self.assertNotIn("ry=", raw.lower(), svg_path)
            root = ET.fromstring(raw)
            self.assertEqual(root.tag.split("}")[-1], "svg", svg_path)
            for elem in root.iter():
                self.assertNotIn("rx", elem.attrib, svg_path)
                self.assertNotIn("ry", elem.attrib, svg_path)
            if os.path.basename(svg_path) == "nfua-emblem.svg":
                self.assertEqual(root.attrib.get("viewBox"), "0 0 540 540")
                rects = [e for e in root.iter() if e.tag.split("}")[-1] == "rect"]
                self.assertEqual(len(rects), 9, "must be exact 3x3 grid with no outer background wrapper")
                fills = [e.attrib.get("fill", "").lower() for e in rects]
                self.assertEqual(fills.count("#38bdf8"), 8)
                self.assertEqual(fills.count("#ffd700"), 1)
                coords = set()
                for e in rects:
                    self.assertEqual(e.attrib.get("width"), "160")
                    self.assertEqual(e.attrib.get("height"), "160")
                    xy = (e.attrib.get("x"), e.attrib.get("y"))
                    coords.add(xy)
                    if e.attrib.get("fill", "").lower() == "#ffd700":
                        self.assertEqual(xy, ("190", "190"))
                self.assertEqual(coords, {(x, y) for x in ("0", "190", "380") for y in ("0", "190", "380")})

    def test_r19_r29_r32_wave1_packages(self):
        fonts = config.package_list("fonts")
        desk = config.package_list("desktop")
        meta = config.package_list("nfua-os-desktop", folder="meta")
        live = set(config.package_list("live-only"))
        never = set(config.package_list("never"))
        self.assertIn("fonts-noto-mono", fonts)
        self.assertIn("libfuse2t64", desk)
        self.assertIn("numlockx", desk)
        want = {"fonts-noto-mono", "libfuse2t64", "numlockx"}
        self.assertTrue(want <= set(meta), sorted(want - set(meta)))
        for name in ("standard", "nvidia"):
            pk = set(config.packages(config.variant(name)))
            self.assertTrue(want <= pk, (name, sorted(want - pk)))
        self.assertEqual(want & live, set())
        self.assertEqual(want & never, set())

    def test_r27_sudoers_pwfeedback_and_hook10_permissions(self):
        import shutil
        import stat
        import subprocess
        import tempfile

        src = os.path.join(paths.CONFIG, "files", "common", "etc", "sudoers.d", "90-nfua-pwfeedback")
        self.assertTrue(os.path.isfile(src))
        with open(src, encoding="utf-8") as f:
            lines = [ln.strip() for ln in f if ln.strip() and not ln.lstrip().startswith("#")]
        self.assertEqual(lines, ["Defaults pwfeedback"])

        visudo = shutil.which("visudo") or ("/usr/sbin/visudo" if os.path.isfile("/usr/sbin/visudo") else None)
        if visudo:
            chk = subprocess.run([visudo, "-cf", src], capture_output=True, text=True)
            self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)

        hook10_path = os.path.join(paths.CONFIG, "hooks", "10-files.sh")
        with open(hook10_path, encoding="utf-8") as f:
            hook10 = f.read()
        self.assertIn("chmod 0440", hook10)
        self.assertIn("90-nfua-pwfeedback", hook10)
        self.assertIn("chown 0:0", hook10)

        os.makedirs(paths.sub("tmp"), exist_ok=True)
        root = tempfile.mkdtemp(prefix="mmdebstrap.nfuatest-", dir=paths.sub("tmp"))
        try:
            os.makedirs(os.path.join(root, "etc"), exist_ok=True)
            env = {"PATH": "/usr/bin:/bin", "LANG": "C",
                   "NFUA_ISO_CONFIG": paths.CONFIG, "NFUA_ISO_BUILD": paths.build_dir()}
            r = subprocess.run(["sh", hook10_path, root], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            sudoers_dir = os.path.join(root, "etc", "sudoers.d")
            sudoers_file = os.path.join(sudoers_dir, "90-nfua-pwfeedback")
            self.assertEqual(stat.S_IMODE(os.stat(sudoers_dir).st_mode), 0o750)
            self.assertEqual(stat.S_IMODE(os.stat(sudoers_file).st_mode), 0o440)
            expected_0644 = [
                "etc/systemd/system.conf.d/90-nfua-fast-shutdown.conf",
                "etc/systemd/user.conf.d/90-nfua-fast-shutdown.conf",
                "etc/sysctl.d/90-nfua-usb-writeback.conf",
                "etc/NetworkManager/conf.d/90-nfua-wifi-powersave.conf",
                "etc/udev/rules.d/90-nfua-hid-no-autosuspend.rules",
                "etc/sysctl.d/90-nfua-gaming.conf",
                "etc/security/limits.d/90-nfua-nofile.conf",
                "etc/systemd/system.conf.d/90-nfua-nofile.conf",
                "etc/systemd/user.conf.d/90-nfua-nofile.conf",
            ]
            for rel in expected_0644:
                p = os.path.join(root, rel)
                self.assertTrue(os.path.isfile(p), rel)
                mode = stat.S_IMODE(os.stat(p).st_mode)
                self.assertEqual(mode & 0o002, 0, (rel, oct(mode)))
                self.assertEqual(mode, 0o644, (rel, oct(mode)))
        finally:
            if os.path.realpath(root).startswith(paths.build_dir() + os.sep):
                shutil.rmtree(root, ignore_errors=True)

    def test_r30_r31_r33_r34_system_defaults_parse_cleanly(self):
        import configparser
        import fnmatch
        import shutil
        import subprocess

        common = os.path.join(paths.CONFIG, "files", "common")

        def read_ini(rel):
            cp = configparser.ConfigParser(interpolation=None)
            cp.optionxform = str
            p = os.path.join(common, rel)
            self.assertTrue(os.path.isfile(p), rel)
            with open(p, encoding="utf-8") as f:
                cp.read_file(f)
            return cp

        def read_sysctl(rel):
            p = os.path.join(common, rel)
            self.assertTrue(os.path.isfile(p), rel)
            for pat in gate.PC_TUNING_PATHS:
                self.assertFalse(fnmatch.fnmatch(rel, pat), (rel, pat))
            out = {}
            with open(p, encoding="utf-8") as f:
                for raw in f:
                    ln = raw.strip()
                    if not ln or ln.startswith("#"):
                        continue
                    self.assertIn("=", ln, (rel, ln))
                    k, v = ln.split("=", 1)
                    out[k.strip()] = v.strip()
            return out

        # R30: systemd fast shutdown drop-ins
        sys_shut = read_ini("etc/systemd/system.conf.d/90-nfua-fast-shutdown.conf")
        self.assertEqual(sys_shut.get("Manager", "DefaultTimeoutStopSec"), "15s")
        usr_shut = read_ini("etc/systemd/user.conf.d/90-nfua-fast-shutdown.conf")
        self.assertEqual(usr_shut.get("Manager", "DefaultTimeoutStopSec"), "10s")

        # R31: USB dirty writeback sysctl
        usb_wb = read_sysctl("etc/sysctl.d/90-nfua-usb-writeback.conf")
        self.assertEqual(usb_wb, {
            "vm.dirty_background_bytes": "16777216",
            "vm.dirty_bytes": "67108864",
        })

        # R33: Wi-Fi powersave off + USB HID no-autosuspend udev rule
        wifi = read_ini("etc/NetworkManager/conf.d/90-nfua-wifi-powersave.conf")
        self.assertEqual(wifi.get("connection", "wifi.powersave"), "2")
        udev_rel = "etc/udev/rules.d/90-nfua-hid-no-autosuspend.rules"
        udev_path = os.path.join(common, udev_rel)
        self.assertTrue(os.path.isfile(udev_path))
        with open(udev_path, encoding="utf-8") as f:
            rules = [ln.strip() for ln in f if ln.strip() and not ln.lstrip().startswith("#")]
        self.assertEqual(len(rules), 1)
        rule = rules[0]
        for tok in ('SUBSYSTEM=="usb"', 'ENV{DEVTYPE}=="usb_interface"', 'ATTR{bInterfaceClass}=="03"',
                    'TEST=="../power/control"', 'ATTR{../power/control}="on"'):
            self.assertIn(tok, rule)
        self.assertNotIn('ATTR{power/control}="on"', rule)
        udevadm = shutil.which("udevadm")
        if udevadm:
            vr = subprocess.run([udevadm, "verify", udev_path], capture_output=True, text=True)
            self.assertEqual(vr.returncode, 0, vr.stdout + vr.stderr)

        # R34: Gaming vm.max_map_count + open-file limits
        gaming = read_sysctl("etc/sysctl.d/90-nfua-gaming.conf")
        self.assertEqual(gaming, {"vm.max_map_count": "2147483642"})

        lim_path = os.path.join(common, "etc/security/limits.d/90-nfua-nofile.conf")
        self.assertTrue(os.path.isfile(lim_path))
        with open(lim_path, encoding="utf-8") as f:
            lim_lines = [ln.split() for ln in f if ln.strip() and not ln.lstrip().startswith("#")]
        self.assertEqual(lim_lines, [
            ["*", "soft", "nofile", "524288"],
            ["*", "hard", "nofile", "524288"],
        ])

        sys_nf = read_ini("etc/systemd/system.conf.d/90-nfua-nofile.conf")
        self.assertEqual(sys_nf.get("Manager", "DefaultLimitNOFILE"), "524288")
        usr_nf = read_ini("etc/systemd/user.conf.d/90-nfua-nofile.conf")
        self.assertEqual(usr_nf.get("Manager", "DefaultLimitNOFILE"), "524288")


class Beta13Release(unittest.TestCase):
    """Beta 1.3 release metadata, retain_versions=3 APT retention, and Beta 1.2 -> 1.3 upgrade script."""

    def test_release_version_fallback_and_title(self):
        import inspect
        import subprocess
        from nfua_iso import release
        self.assertEqual(release._release_version([{}]), "beta1.3")
        self.assertEqual(release._release_title("beta1.3"), "NFUA OS 26.04 Beta 1.3 (beta1.3, amd64)")
        sig = inspect.signature(release.build_apt_repo)
        self.assertEqual(sig.parameters["retain_versions"].default, 3)
        self.assertEqual(subprocess.call(["dpkg", "--compare-versions", "26.04~beta1.3", "gt", "26.04~beta1.2"]), 0)
        self.assertEqual(subprocess.call(["dpkg", "--compare-versions", "26.04~beta1.3", "lt", "26.04"]), 0)

    def test_apt_repo_retains_three_versions_and_evicts_fourth(self):
        import subprocess
        import tempfile
        from nfua_iso import release
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            apt_dir = os.path.join(d, "apt")

            def make_deb(dest, pkg, ver, payload):
                os.makedirs(dest, exist_ok=True)
                st = os.path.join(d, f"stage-{pkg}-{ver}-{payload}")
                os.makedirs(os.path.join(st, "DEBIAN"), exist_ok=True)
                os.makedirs(os.path.join(st, "usr/share/doc", pkg), exist_ok=True)
                _write(os.path.join(st, "usr/share/doc", pkg, "note.txt"), payload + "\n")
                _write(
                    os.path.join(st, "DEBIAN/control"),
                    f"Package: {pkg}\nVersion: {ver}\nArchitecture: all\n"
                    "Maintainer: NFUA OS <hinoobfromua@gmail.com>\nDescription: test pkg\n",
                )
                out_deb = os.path.join(dest, f"{pkg}_{ver}_all.deb")
                subprocess.run(["dpkg-deb", "--root-owner-group", "-b", st, out_deb], check=True, capture_output=True)
                return out_deb

            def indexed_versions():
                idx_p = os.path.join(apt_dir, "dists/resolute/main/binary-amd64/Packages")
                with open(idx_p, encoding="utf-8") as f:
                    stanzas = [debs.control(b) for b in f.read().split("\n\n") if b.strip()]
                return {s["Version"] for s in stanzas if s["Package"] == "nfua-ret3"}

            def pool_files():
                pdir = os.path.join(apt_dir, "pool/main/n/nfua-ret3")
                return set(os.listdir(pdir)) if os.path.isdir(pdir) else set()

            for ver, payload in (
                ("26.04~beta1.1", "v11"),
                ("26.04~beta1.2", "v12"),
                ("26.04~beta1.3", "v13"),
            ):
                src_dir = os.path.join(d, f"debs-{payload}")
                make_deb(src_dir, "nfua-ret3", ver, payload)
                release.build_apt_repo(src_dir, apt_dir, sign=False)

            self.assertEqual(indexed_versions(), {"26.04~beta1.1", "26.04~beta1.2", "26.04~beta1.3"})
            self.assertEqual(
                pool_files(),
                {
                    "nfua-ret3_26.04~beta1.1_all.deb",
                    "nfua-ret3_26.04~beta1.2_all.deb",
                    "nfua-ret3_26.04~beta1.3_all.deb",
                },
            )

            # Publishing a 4th version retains the 3 newest and evicts the oldest (beta1.1)
            src_v14 = os.path.join(d, "debs-v14")
            make_deb(src_v14, "nfua-ret3", "26.04~beta1.4", "v14")
            release.build_apt_repo(src_v14, apt_dir, sign=False)
            self.assertEqual(indexed_versions(), {"26.04~beta1.2", "26.04~beta1.3", "26.04~beta1.4"})
            self.assertEqual(
                pool_files(),
                {
                    "nfua-ret3_26.04~beta1.2_all.deb",
                    "nfua-ret3_26.04~beta1.3_all.deb",
                    "nfua-ret3_26.04~beta1.4_all.deb",
                },
            )

    def test_upgrade_beta12_to_13_script_and_cli_validation(self):
        import stat
        import subprocess
        import tempfile
        up_sh = os.path.join(REPO, "tests", "upgrade-beta1.2-to-1.3.sh")
        self.assertTrue(os.path.isfile(up_sh), "tests/upgrade-beta1.2-to-1.3.sh must exist")
        self.assertTrue(os.access(up_sh, os.X_OK), "tests/upgrade-beta1.2-to-1.3.sh must be executable")
        self.assertEqual(stat.S_IMODE(os.stat(up_sh).st_mode) & 0o111, 0o111)
        subprocess.run(["bash", "-n", up_sh], check=True)
        subprocess.run(["sh", "-n", up_sh], check=True)
        with open(up_sh, encoding="utf-8") as f:
            txt = f.read()
        for tok in (
            "beta1.2-baseline/nfua-os-beta1.2-amd64.iso",
            "$B/out/apt",
            "--click 120:655,331",
            "10.0.2.2:",
            "Pin-Priority: 50",
            "UPGRADE_RC=0:0",
            r"nfua-os-desktop 26\.04~beta1\.3",
            r"nfua-release 26\.04~beta1\.3",
            r"nfua-keyring 26\.04~beta1\.3",
            r"python3-nfua-common 0\.2\.54",
            r"nfua-session 0\.1\.4",
            "AUDIT=0 HOLD=0 BADPKG=0",
            "FAILED_UNITS=0",
            "LIGHTDM=active",
            "ROOT=0:0:755",
            "Enabled: yes",
        ):
            self.assertIn(tok, txt, tok)
        r_help = subprocess.run([up_sh, "--help"], capture_output=True, text=True)
        self.assertEqual(r_help.returncode, 0)
        self.assertIn("--disk-gb", r_help.stdout)
        r_small = subprocess.run([up_sh, "--disk-gb", "19"], capture_output=True, text=True)
        self.assertEqual(r_small.returncode, 2)
        self.assertIn(">= 20 GB", r_small.stderr)
        with tempfile.TemporaryDirectory(dir=paths.build_dir()) as d:
            r_20 = subprocess.run(
                [up_sh, "--disk-gb", "20", "--iso", os.path.join(d, "nope.iso")],
                capture_output=True, text=True,
            )
            self.assertEqual(r_20.returncode, 2)
            self.assertIn("missing Beta 1.2 ISO", r_20.stderr)


if __name__ == "__main__":
    res = unittest.main(verbosity=2, exit=False).result
    bad = len(res.failures) + len(res.errors)
    print("%d passed, %d failed" % (res.testsRun - bad - len(res.skipped), bad))
    sys.exit(1 if bad else 0)
