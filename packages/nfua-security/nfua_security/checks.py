"""The checks: one function per area, each returning a tile (a plain dict, also the JSON of
`--list --json`). Every check only reads (see `probes`); a check never raises: what it cannot
read becomes an "unknown" tile with the reason.

A tile:
    {"id": "firewall", "title": "Firewall", "state": "good" | "warn" | "bad" | "off" | "unknown",
     "status": one line under the title,
     "details": [[label, value], ...]     the rows of the area's page,
     "note": a longer plain sentence or "",
     "fix": {"label", "app", "args"} or None      the button that opens the owning app,
     "more": [{"label", "app", "args"}, ...]      further links,
     "source": what was read ("nfua-firewall --list --json"), "took": seconds}

States: good = protected; warn = worth a look (may be dismissed); bad = needs action now;
off = optional and not set up (counted nowhere: no fake protection); unknown = could not tell.
"""
import concurrent.futures
import os
import re
import time

from nfua_common import fmt

from . import probes

GOOD, WARN, BAD, OFF, UNKNOWN = "good", "warn", "bad", "off", "unknown"
STATES = (GOOD, WARN, BAD, OFF, UNKNOWN)
RANK = {BAD: 0, WARN: 1, UNKNOWN: 2, OFF: 3, GOOD: 4}      # worst first

TITLES = {
    "firewall": "Firewall",
    "updates": "Updates",
    "restore": "Restore points",
    "backup": "Backup",
    "encryption": "Disk encryption",
    "secureboot": "Secure Boot",
    "account": "Account",
    "firmware": "Firmware",
    "antivirus": "Virus scanner",
    "mitigations": "CPU Mitigations",
}
ORDER = tuple(TITLES)

DAY = 86400.0
EFI_GLOBAL = "8be4df61-93ca-11d2-aa0d-00e098032b8c"
SIGNATURES_OLD_DAYS = 7          # virus definitions older than this: warn
FIRMWARE_LIST_OLD_DAYS = 30      # the firmware list (fwupd metadata) older than this: warn
BACKUP_OLD_DAYS = 14             # last good backup older than this: warn
RESTORE_OLD_DAYS = 30            # newest restore point older than this: warn


def action(label, app, *args):
    return {"label": label, "app": app, "args": [str(a) for a in args]}


def tile(area, state, status, details=(), fix=None, more=(), note="", source="", tier=None):
    if tier is None:
        tier = {GOOD: "protected", WARN: "recommended", BAD: "action", OFF: "optional",
                UNKNOWN: "unknown"}.get(state, "unknown")
    return {"id": area, "title": TITLES[area], "state": state, "tier": tier, "status": status,
            "details": [[str(a), str(b)] for a, b in details], "note": note, "fix": fix,
            "more": [m for m in more if m], "source": source}


def days_ago(t, now):
    return (now - float(t)) / DAY


def ago_text(t, now):
    """'today', 'yesterday', '5 days ago' (whole days)."""
    d = int(days_ago(t, now))
    if d <= 0:
        return "today"
    if d == 1:
        return "yesterday"
    return "%s days ago" % fmt.num(d)


def when(t):
    return fmt.datetime(t) if t else "never"


def plural(n, one, many=None):
    return "%s %s" % (fmt.num(n), one if n == 1 else (many or one + "s"))


# ======================================================================== disk encryption
def _mounts(p):
    """{mount point: (source, fstype)} from /proc/self/mounts (escapes undone)."""
    out = {}
    txt = p.read("/proc/self/mounts", "") or ""
    for line in txt.splitlines():
        f = line.split()
        if len(f) >= 3:
            un = lambda s: re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)  # noqa: E731
            out[un(f[1])] = (un(f[0]), f[2])
    return out


def _mount_of(path, mounts):
    best = "/"
    for mp in mounts:
        if (path == mp or path.startswith(mp.rstrip("/") + "/")) and len(mp) > len(best):
            best = mp
    return best


def _crypt_chain(p, dev):
    """True when a block device sits on an encrypted (crypt) layer, False when not, None when
    it cannot be told (not a block device, lsblk missing)."""
    if not dev.startswith("/dev/"):
        return None
    r = p.run(["lsblk", "-J", "-s", "-o", "NAME,TYPE,FSTYPE", dev], timeout=10)
    d = r.json() if r.ok else None
    if not isinstance(d, dict) or not d.get("blockdevices"):
        return None
    found = []

    def walk(nodes):
        for n in nodes or []:
            found.append((n.get("type") or "", n.get("fstype") or ""))
            walk(n.get("children"))
    walk(d["blockdevices"])
    return any(t == "crypt" or fs == "crypto_LUKS" for t, fs in found)


def check_encryption(p):
    mounts = _mounts(p)
    if "/" not in mounts:
        return tile("encryption", UNKNOWN, "Could not read which drive holds the system",
                    source="/proc/self/mounts")
    rows, plain, unknown = [], [], []
    places = [("/", "System drive")]
    if "/home" in mounts:
        places.append(("/home", "Home folders"))
    for mp, name in places:
        src, fs = mounts[mp]
        enc = _crypt_chain(p, src)
        rows.append((name, {True: "Encrypted", False: "Not encrypted", None: "Cannot tell"}[enc]))
        (plain if enc is False else unknown if enc is None else []).append(name)
    swaps = (p.read("/proc/swaps", "") or "").splitlines()[1:]
    for line in swaps:
        f = line.split()
        if len(f) < 2:
            continue
        name, kind = re.sub(r"\\040", " ", f[0]), f[1]
        if os.path.basename(name).startswith("zram"):
            rows.append(("Swap in memory (zram)", "Never written to a drive"))
            continue
        dev = mounts[_mount_of(name, mounts)][0] if kind == "file" else name
        enc = _crypt_chain(p, dev)
        rows.append(("Swap %s" % ("file" if kind == "file" else "partition"),
                     {True: "Encrypted", False: "Not encrypted", None: "Cannot tell"}[enc]))
        if enc is False:
            plain.append("swap")
    more = [action("Disk Management", "nfua-diskmgmt")]
    if not plain and not unknown:
        return tile("encryption", GOOD, "The system drive is encrypted", rows, more=more,
                    note="Without the password nobody can read the files, even with the drive taken out.",
                    source="lsblk, /proc/self/mounts, /proc/swaps")
    if "System drive" in plain:
        return tile("encryption", OFF, "Not encrypted (optional)", rows, more=more,
                    note="On a personal desktop, disk encryption is optional. Full-disk encryption is chosen "
                         "when NFUA OS is installed; an installed system is not encrypted in place.",
                    source="lsblk, /proc/self/mounts, /proc/swaps", tier="optional")
    if plain:
        return tile("encryption", OFF, "Part of the system is not encrypted (%s)" % ", ".join(plain).lower(), rows,
                    more=more, note="What is written there can be read without the password.",
                    source="lsblk, /proc/self/mounts, /proc/swaps", tier="optional")
    return tile("encryption", UNKNOWN, "Could not tell whether the drive is encrypted", rows, more=more,
                note="lsblk did not describe the drive.", source="lsblk")


# ======================================================================== Secure Boot
def _efi_byte(p, name):
    b = p.read_bytes("/sys/firmware/efi/efivars/%s-%s" % (name, EFI_GLOBAL))
    if not b or len(b) < 5:
        return None
    return b[4]


def check_secureboot(p):
    rows = []
    tpm = [e for e in p.entries("/sys/class/tpm") if e.startswith("tpm") and not e.startswith("tpmrm")]
    if tpm:
        major = p.read("/sys/class/tpm/%s/tpm_version_major" % tpm[0], "")
        tpm_text = "Found" + (" (version %s)" % ("2.0" if major == "2" else major) if major else "")
    else:
        tpm_text = "Not found"
    lock = p.read("/sys/kernel/security/lockdown", "")
    m = re.search(r"\[(\w+)\]", lock or "")
    lock_text = {"none": "Off", "integrity": "Integrity", "confidentiality": "Confidentiality"}.get(
        m.group(1) if m else "", "Not available")
    more = [action("System Information", "nfua-msinfo")]
    note = ("Secure Boot is switched on in the PC's firmware settings (the setup screen shown while the PC "
            "starts). Drivers that are not signed for this PC, for example some graphics drivers, stop "
            "loading once it is on: check that first.")
    if not p.exists("/sys/firmware/efi"):
        rows += [("Start mode", "Legacy BIOS"), ("Security chip (TPM)", tpm_text), ("Kernel lockdown", lock_text)]
        return tile("secureboot", OFF, "Legacy BIOS mode (optional)", rows, more=more,
                    note="Secure Boot needs UEFI start mode. On a personal desktop this is optional.",
                    source="/sys/firmware/efi", tier="optional")
    sb = _efi_byte(p, "SecureBoot")
    setup = _efi_byte(p, "SetupMode")
    source = "/sys/firmware/efi/efivars"
    if sb is None:
        r = p.run(["mokutil", "--sb-state"], timeout=10)
        t = (r.out or "") + (r.err or "")
        if "enabled" in t.lower():
            sb = 1
        elif "disabled" in t.lower():
            sb = 0
        source = "mokutil --sb-state"
    rows += [("Start mode", "UEFI"),
             ("Secure Boot", {1: "On", 0: "Off", None: "Cannot tell"}[1 if sb else 0 if sb == 0 else None]),
             ("Setup mode", "Yes (no platform key)" if setup == 1 else "No" if setup == 0 else "Cannot tell"),
             ("Security chip (TPM)", tpm_text), ("Kernel lockdown", lock_text)]
    if sb:
        return tile("secureboot", GOOD, "On", rows, more=more,
                    note="Only signed start-up programs and drivers are loaded.", source=source)
    if sb == 0:
        return tile("secureboot", OFF, "Off (optional)", rows, more=more, note=note, source=source, tier="optional")
    return tile("secureboot", UNKNOWN, "Could not read the Secure Boot setting", rows, more=more, source=source)


# ======================================================================== firmware
def hsi_level(attrs):
    """fwupd's host security level: the highest level whose attributes (and all below) pass."""
    level = 0
    for lv in range(1, 6):
        at = [a for a in attrs if a.get("HsiLevel") == lv]
        if not at or not all("success" in (a.get("Flags") or []) for a in at):
            break
        level = lv
    return level


def _firmware_updates_fwupd(p):
    """[(device, version, new version)] straight from fwupd, or (None, why)."""
    flags = ["--json", "--no-unreported-check", "--no-metadata-check", "--no-remote-check"]
    r = p.run(["fwupdmgr", "get-updates"] + flags, timeout=30)
    if r.rc is None:
        return None, r.why
    d = r.json()
    if isinstance(d, dict):
        out = []
        for dev in d.get("Devices") or []:
            rels = [x for x in dev.get("Releases") or [] if "is-upgrade" in (x.get("Flags") or [])]
            if rels:
                out.append((dev.get("Name") or "?", dev.get("Version") or "?", rels[0].get("Version") or "?"))
        return out, ""
    if r.rc == 2:                       # fwupd's "nothing to do"
        return [], ""
    first = (r.err or r.out or "").strip().splitlines()
    return None, first[0][:200] if first else "exit %s" % r.rc


def check_firmware(p):
    """Device Manager owns firmware updates (`nfua-devmgr --drivers --firmware --json`, its
    Drivers view); while the installed Device Manager is older, fwupd itself is asked."""
    get = action("Install fwupd", "nfua-install", "--page", "browse", "--package", "fwupd")
    fix = action("Device Manager", "nfua-devmgr", "--view", "drivers")
    d, _why = p.app_json("nfua-devmgr", "--drivers", "--firmware", "--json", timeout=60)
    if isinstance(d, dict) and isinstance(d.get("devices"), list):
        source = "nfua-devmgr --drivers --firmware --json"
        if not d.get("present", True):
            return tile("firmware", OFF, "Not checked: the firmware updater (fwupd) is not installed", fix=get,
                        note="fwupd, from App Installer, reads which devices of this PC have newer "
                             "firmware from their makers.", source=source)
        if d.get("error"):
            return tile("firmware", UNKNOWN, "Could not ask the firmware updater", [("Why", d["error"])], fix=fix,
                        source=source)
        updates = [(x.get("name") or "?", x.get("version") or "?", (x.get("updates") or [{}])[0].get("version") or "?")
                   for x in d["devices"] if x.get("updates")]
    else:
        source = "fwupdmgr get-updates"
        if not p.which("fwupdmgr"):
            return tile("firmware", OFF, "Not checked: the firmware updater (fwupd) is not installed", fix=get,
                        note="fwupd, from App Installer, reads which devices of this PC have newer "
                             "firmware from their makers.", source="fwupdmgr")
        updates, why = _firmware_updates_fwupd(p)
        if updates is None:
            return tile("firmware", UNKNOWN, "Could not ask the firmware updater", [("Why", why)], fix=fix,
                        source=source)
    rows = [("%s" % n, "%s → %s" % (v, nv)) for n, v, nv in updates]
    rem = p.run(["fwupdmgr", "get-remotes", "--json"], timeout=15).json()
    newest = None
    if isinstance(rem, dict):
        ts = [x.get("Mtime") for x in rem.get("Remotes") or []
              if x.get("Enabled") and x.get("Kind") == "download" and x.get("Mtime")]
        newest = max(ts) if ts else None
    rows.append(("List of updates fetched", "%s (%s)" % (when(newest), ago_text(newest, p.now)) if newest else "Never"))
    sec = p.run(["fwupdmgr", "security", "--json", "--no-unreported-check"], timeout=20).json()
    if isinstance(sec, dict) and sec.get("SecurityAttributes"):
        rows.append(("Host security level (fwupd)", "HSI:%d of 5" % hsi_level(sec["SecurityAttributes"])))
    if updates:
        return tile("firmware", WARN, "%s available" % plural(len(updates), "firmware update"), rows, fix=fix,
                    note="Firmware updates are installed at the next restart; keep the PC on power meanwhile.",
                    source=source)
    if not newest or days_ago(newest, p.now) > FIRMWARE_LIST_OLD_DAYS:
        return tile("firmware", WARN, "No updates found, but the list is %s" % (
                    "never fetched" if not newest else "%s days old" % fmt.num(int(days_ago(newest, p.now)))),
                    rows, fix=fix, note="Fetch the list again in Device Manager to see newer firmware.",
                    source="fwupdmgr get-remotes")
    return tile("firmware", GOOD, "No firmware updates found", rows, fix=fix, source=source)


# ======================================================================== virus scanner
def _signature_time(p):
    """Newest virus definition file time (ClamAV's database folder), or None."""
    best = None
    for name in p.entries("/var/lib/clamav"):
        if name.endswith((".cvd", ".cld")):
            t = p.mtime("/var/lib/clamav/" + name)
            if t and (best is None or t > best):
                best = t
    return best


def check_antivirus(p):
    get = action("Install ClamAV", "nfua-install", "--page", "browse", "--package", "clamav")
    scanner = p.which("clamscan") or p.which("clamdscan")
    if not scanner:
        rows = []
        d, _ = p.app_json("nfua-install", "--show", "clamav", "--json", timeout=20)
        if isinstance(d, dict) and d.get("version"):
            rows.append(("Available in App Installer", "ClamAV %s (package clamav)" % d["version"]))
        return tile("antivirus", OFF, "None installed (optional)", rows, fix=get,
                    note="NFUA OS has no virus scanner of its own and does not pretend to. ClamAV is a free "
                         "scanner you can add from App Installer; it checks files when you "
                         "ask it to.", source="clamscan")
    t = _signature_time(p)
    upd = p.systemd_active("clamav-freshclam.service")
    onacc = p.systemd_active("clamav-clamonacc.service")
    daemon = p.systemd_active("clamav-daemon.service")
    rows = [("Scanner", "ClamAV"),
            ("Virus definitions", "%s (%s)" % (when(t), ago_text(t, p.now)) if t else "None found"),
            ("Definition updates", "Automatic" if upd == "active" else "Not running"),
            ("Scan service", "Running" if daemon == "active" else "Not running"),
            ("Files checked as they open", "Yes" if onacc == "active" else "No (scans when asked)")]
    fix = action("App Installer", "nfua-install", "--page", "updates")
    if not t:
        return tile("antivirus", WARN, "ClamAV has no virus definitions yet", rows, fix=fix,
                    note="Definitions are fetched by the clamav-freshclam service.", source="/var/lib/clamav")
    if days_ago(t, p.now) > SIGNATURES_OLD_DAYS:
        return tile("antivirus", WARN, "Virus definitions are %s days old" % fmt.num(int(days_ago(t, p.now))),
                    rows, fix=fix, note="Definitions are fetched by the clamav-freshclam service.",
                    source="/var/lib/clamav")
    return tile("antivirus", GOOD, "ClamAV installed, definitions up to date", rows, fix=fix,
                note="" if onacc == "active" else "ClamAV checks files when you ask it to; it does not "
                                                  "watch files as they are opened.",
                source="/var/lib/clamav")


# ======================================================================== CPU mitigations (M-106)
def check_mitigations(p):
    """Read-only check of /proc/cmdline and /sys/devices/system/cpu/vulnerabilities/."""
    cmdline = (p.read("/proc/cmdline", "") or "").strip()
    tokens = cmdline.split()
    off_flags = [t for t in tokens if t == "mitigations=off" or t in ("nopti", "nospectre_v1", "nospectre_v2")
                 or t.startswith(("spectre_v2=off", "mitigations=off"))]
    vuln_dir = "/sys/devices/system/cpu/vulnerabilities"
    vulns = sorted(p.entries(vuln_dir))
    mitigated = 0
    vulnerable = 0
    not_affected = 0
    sample_rows = []
    for name in vulns:
        val = (p.read("%s/%s" % (vuln_dir, name), "") or "").strip()
        low = val.lower()
        if low.startswith("not affected"):
            not_affected += 1
        elif low.startswith("vulnerable"):
            vulnerable += 1
        elif val:
            mitigated += 1
        if len(sample_rows) < 6 and val:
            sample_rows.append((name.replace("_", " ").title(), val[:120]))
    mode_off = bool(off_flags) or (vulnerable > 0 and mitigated == 0 and bool(vulns))
    rows = [("Current boot", "Off (max performance)" if mode_off else "On (safe default)")]
    if off_flags:
        rows.append(("Kernel flag", " ".join(off_flags)))
    if vulns:
        rows.append(("CPU checks", "%d mitigated, %d vulnerable, %d not affected" % (
            mitigated, vulnerable, not_affected)))
    rows.extend(sample_rows)
    fix = action("Performance", "nfua-settings", "--page", "performance")
    more = [action("System Properties", "nfua-sysprop", "--performance")]
    note = ("CPU hardware mitigations guard against Spectre/Meltdown-style side channels. "
            "Disabling them reduces syscall and I/O overhead on personal single-user PCs; "
            "1 click + restart in System → Performance restores full protection.")
    if mode_off:
        return tile("mitigations", OFF, "Off (max performance mode)", rows, fix=fix, more=more,
                    note=note, source="/proc/cmdline, /sys/devices/system/cpu/vulnerabilities", tier="optional")
    return tile("mitigations", GOOD, "On (safe default)", rows, fix=fix, more=more,
                note=note, source="/proc/cmdline, /sys/devices/system/cpu/vulnerabilities")


# ======================================================================== the app-owned areas
from .owned import check_account, check_backup, check_firewall, check_restore, check_updates  # noqa: E402

CHECKS = {
    "firewall": check_firewall,
    "updates": check_updates,
    "restore": check_restore,
    "backup": check_backup,
    "encryption": check_encryption,
    "secureboot": check_secureboot,
    "account": check_account,
    "firmware": check_firmware,
    "antivirus": check_antivirus,
    "mitigations": check_mitigations,
}


def run_one(area, probe=None):
    p = probe or probes.Probe()
    t0 = time.monotonic()
    try:
        t = CHECKS[area](p)
    except Exception as e:                       # a check never takes the page down
        t = tile(area, UNKNOWN, "Could not check this", [("Why", "%s: %s" % (type(e).__name__, e))])
    t["took"] = round(time.monotonic() - t0, 3)
    return t


def run_all(areas=None, probe=None, workers=9, on_tile=None):
    """Every check at once (each on its own thread); `on_tile(tile)` as each one ends. Returns
    the tiles in ORDER."""
    areas = [a for a in (areas or ORDER) if a in CHECKS]
    p = probe or probes.Probe()
    out = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(workers, len(areas)))) as ex:
        futs = {ex.submit(run_one, a, p): a for a in areas}
        for f in concurrent.futures.as_completed(futs):
            t = f.result()
            out[t["id"]] = t
            if on_tile:
                on_tile(t)
    return [out[a] for a in areas]


def fingerprint(t):
    """What a dismissal is tied to: the area's state and status line."""
    return "%s:%s" % (t["state"], t["status"])


def is_dismissed(t, dismissed):
    fp = (dismissed or {}).get(t["id"]) if isinstance(dismissed, dict) else ("*" if t["id"] in (dismissed or ())
                                                                              else None)
    return bool(fp and t["state"] in (WARN, OFF, UNKNOWN) and fp in ("*", fingerprint(t)))


def apply_dismissed(tiles, dismissed):
    """Mark dismissed recommendations / optional tips (a red emergency is never hidden; a changed status shows again)."""
    for t in tiles:
        t["dismissed"] = is_dismissed(t, dismissed)
    return tiles


def counted_state(t):
    return GOOD if t.get("dismissed") else t["state"]


def summary(tiles):
    """The home page's headline: {"state", "title", "text", "bad", "warn", "unknown", "optional", "dismissed"}."""
    bad = [t for t in tiles if counted_state(t) == BAD]
    warn = [t for t in tiles if counted_state(t) == WARN]
    unk = [t for t in tiles if counted_state(t) == UNKNOWN]
    opt = [t for t in tiles if not t.get("dismissed") and t["state"] == OFF]
    dis = [t for t in tiles if t.get("dismissed")]
    s = {"bad": [t["id"] for t in bad], "warn": [t["id"] for t in warn], "unknown": [t["id"] for t in unk],
         "optional": [t["id"] for t in opt], "dismissed": [t["id"] for t in dis]}
    if bad:
        s.update(state=BAD, title="Action needed",
                 text="%s needs your attention now." % (bad[0]["title"] if len(bad) == 1 else
                                                         plural(len(bad), "area")))
    elif warn:
        s.update(state=WARN, title="Worth a look",
                 text="%s recommended to review. Everything else is fine." % (
                     warn[0]["title"] if len(warn) == 1 else plural(len(warn), "area")))
    elif unk:
        s.update(state=UNKNOWN, title="Mostly protected",
                 text="No active warnings, though %s could not be checked." % plural(len(unk), "area"))
    else:
        s.update(state=GOOD, title="All good \u2713",
                 text="Zero active warnings. Everything looks good on this PC.")
    return s
