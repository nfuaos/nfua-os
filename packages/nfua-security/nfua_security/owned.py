"""The areas another shell app owns: read through that app's own `--list --json` (read-only in
every app, also from an automation session), the button opens that app at the right page.

    firewall  nfua-firewall --list --json             enabled, status, networks, defaults, read_error
    updates   nfua-install --updates list --json       counts {total, security}, last_checked, errors, auto
    restore   nfua-restore --list --json               protection, points [{id, time, type}] (being built:
                                                       read tolerantly)
    backup    nfua-backup --list --json                settings.target, last, last_ok, schedule
    account   nfua-accounts --list --json              me, users [{name, password_mode, type}], autologin

Other apps are found by their new names through `nfua_common.apps` (old commands during the
rename), never by a path written here.
"""
import datetime
import re

from nfua_common import fmt

from .checks import (BACKUP_OLD_DAYS, BAD, GOOD, OFF, RESTORE_OLD_DAYS, UNKNOWN, WARN, action, ago_text, days_ago,
                     plural, tile, when)


def not_read(area, app, why, fix=None):
    if why == "not installed":
        return tile(area, OFF, "Not checked: %s is not installed" % app, [("App", app)], fix=fix,
                    source="%s --list --json" % app)
    return tile(area, UNKNOWN, "Could not read the state", [("Why", why)], fix=fix, source=app)


# ======================================================================== firewall
def check_firewall(p):
    fix_on = action("NFUA Firewall", "nfua-firewall", "--page", "onoff")
    d, why = p.app_json("nfua-firewall", "--list", "--json")
    if d is None:
        return not_read("firewall", "NFUA Firewall", why, fix=action("NFUA Firewall", "nfua-firewall"))
    status = str(d.get("status") or "")
    rows = []
    nets = d.get("networks") or []
    for n in nets:
        cat = n.get("category") or ""
        rows.append((n.get("name") or n.get("device") or n.get("id") or "Network",
                     {"private": "Private network", "public": "Public network"}.get(cat, cat or "?")))
    defaults = d.get("defaults") or {}
    inc = str(defaults.get("incoming") or "")
    if inc:
        rows.append(("Incoming connections", {"deny": "Blocked unless allowed", "reject": "Refused unless allowed",
                                              "allow": "Allowed"}.get(inc, inc)))
    bl = d.get("block_all") or {}
    for k in ("private", "public"):
        if bl.get(k):
            rows.append(("Block everything (%s)" % k, "On"))
    rows.insert(0, ("Firewall", "On" if status == "active" else "Off" if status == "inactive" else
                    (status or "Cannot tell")))
    rows.insert(1, ("Starts with the PC", "Yes" if d.get("enabled") else "No"))
    src = "nfua-firewall --list --json"
    more = [action("Allow an app through the firewall", "nfua-firewall", "--page", "apps")]
    if status == "active":
        if inc == "allow":
            return tile("firewall", WARN, "On, but incoming connections are allowed", rows, fix=fix_on, more=more,
                        note="Programs from other computers can connect to this PC unless a rule blocks them.",
                        source=src)
        if not d.get("enabled"):
            return tile("firewall", WARN, "On now, but off after a restart", rows, fix=fix_on, more=more, source=src)
        return tile("firewall", GOOD, "On", rows, fix=action("NFUA Firewall", "nfua-firewall"), more=more,
                    note="Connections from other computers are checked against the firewall rules.", source=src)
    if status == "inactive":
        return tile("firewall", WARN, "Off — recommended to turn on", rows,
                    fix=action("Turn on Firewall", "nfua-firewall", "--page", "onoff"), more=more,
                    note="Turning on the firewall helps block unexpected incoming connections from the network.",
                    source=src, tier="recommended")
    reason = d.get("note") or d.get("read_error") or status or "no status"
    return tile("firewall", UNKNOWN, "Could not read whether the firewall is on", rows + [("Why", reason)],
                fix=action("NFUA Firewall", "nfua-firewall"), source=src)


# ======================================================================== updates
def check_updates(p):
    fix = action("App Installer", "nfua-install", "--page", "updates")
    d, why = p.app_json("nfua-install", "--updates", "list", "--json", timeout=60)
    if d is None:
        return not_read("updates", "App Installer", why, fix=fix)
    counts = d.get("counts") or {}
    total = int(counts.get("total") or len(d.get("updates") or []))
    sec = int(counts.get("security") or sum(1 for u in d.get("updates") or [] if u.get("security")))
    last = d.get("last_checked")
    auto = d.get("auto") or {}
    errors = d.get("errors") or []
    rows = [("Security updates waiting", fmt.num(sec)), ("All updates waiting", fmt.num(total)),
            ("Last checked", "%s (%s)" % (when(last), ago_text(last, p.now)) if last else "Never"),
            ("Automatic updates", "On" if auto.get("enabled") else "Off")]
    if errors:
        rows.append(("Problem", str(errors[0] if not isinstance(errors[0], dict) else
                                   errors[0].get("text") or errors[0].get("why") or errors[0])[:200]))
    src = "nfua-install --updates list --json"
    if sec:
        return tile("updates", WARN, "%s waiting" % plural(sec, "security update"), rows, fix=fix,
                    note="Security updates close holes that are already known; install them soon.", source=src)
    if not last or days_ago(last, p.now) > 7:
        return tile("updates", WARN, "Not checked for updates %s" % ("yet" if not last else "for %s days" % fmt.num(
                    int(days_ago(last, p.now)))), rows, fix=fix, source=src)
    if total:
        return tile("updates", GOOD, "No security updates waiting (%s)" % plural(total, "other update"), rows,
                    fix=fix, source=src)
    return tile("updates", GOOD, "Up to date", rows, fix=fix, source=src)


# ======================================================================== restore points
def _point_time(pt):
    for k in ("time", "created", "date", "when"):
        v = pt.get(k)
        if isinstance(v, (int, float)) and v > 0:
            return float(v)
    m = re.match(r"^(\d{8})-(\d{6})", str(pt.get("id") or ""))
    if m:
        try:
            return datetime.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").timestamp()
        except ValueError:
            return None
    return None


def _protection(d):
    for k in ("protection", "enabled", "on"):
        if isinstance(d.get(k), bool):
            return d[k]
    for sub in ("settings", "config", "protection"):
        s = d.get(sub)
        if isinstance(s, dict):
            for k in ("protection", "enabled", "on"):
                if isinstance(s.get(k), bool):
                    return s[k]
    return None


def check_restore(p):
    fix = action("System Protection", "nfua-sysprop", "--tab", "protection")
    d, why = p.app_json("nfua-restore", "--list", "--json", timeout=30)
    if d is None:
        if why == "not installed":
            return tile("restore", OFF, "Not set up: restore points are not installed yet",
                        [("App", "Restore points")], source="nfua-restore --list --json",
                        note="Restore points keep a copy of the system part (never your files) so a bad update "
                             "or driver can be undone.")
        return not_read("restore", "Restore points", why, fix=fix)
    points = [x for x in (d.get("points") or []) if isinstance(x, dict)]
    times = [t for t in (_point_time(x) for x in points) if t]
    newest = max(times) if times else None
    on = _protection(d)
    rows = [("System protection", {True: "On", False: "Off", None: "Cannot tell"}[on]),
            ("Restore points", fmt.num(len(points))),
            ("Newest point", "%s (%s)" % (when(newest), ago_text(newest, p.now)) if newest else "None")]
    src = "nfua-restore --list --json"
    if on is False:
        return tile("restore", WARN, "System protection is off", rows, fix=fix,
                    note="No restore points are made before updates or driver changes.", source=src)
    if not newest:
        return tile("restore", WARN, "No restore point yet", rows, fix=fix, source=src)
    if days_ago(newest, p.now) > RESTORE_OLD_DAYS:
        return tile("restore", WARN, "Newest restore point is %s days old" % fmt.num(int(days_ago(newest, p.now))),
                    rows, fix=fix, source=src)
    return tile("restore", GOOD, "Newest point %s" % ago_text(newest, p.now), rows, fix=fix, source=src)


# ======================================================================== backup
def check_backup(p):
    fix = action("Backup and Restore", "nfua-backup")
    d, why = p.app_json("nfua-backup", "--list", "--json", timeout=30)
    if d is None:
        return not_read("backup", "Backup and Restore", why, fix=fix)
    s = d.get("settings") or {}
    target = s.get("target") or ""
    last, last_ok = d.get("last") or {}, d.get("last_ok") or {}
    sched = d.get("schedule") or {}
    ok_t = last_ok.get("finished") or last_ok.get("started")
    rows = [("Backup drive", target or "Not chosen"),
            ("Last good backup", "%s (%s)" % (when(ok_t), ago_text(ok_t, p.now)) if ok_t else "Never"),
            ("Schedule", sched.get("text") or {"off": "Off"}.get(sched.get("setting"), sched.get("setting") or "Off"))]
    if target and d.get("target_missing"):
        rows.append(("Drive now", str(d.get("target_missing"))))
    src = "nfua-backup --list --json"
    if not target:
        return tile("backup", WARN, "No backup set up", rows, fix=action("Set up a backup", "nfua-backup"),
                    note="A copy of your files on another drive keeps them when this drive fails or a file is "
                         "lost.", source=src)
    if last and last.get("done") is False:
        why_t = str(last.get("why") or "")
        return tile("backup", WARN, "The last backup did not finish", rows + ([("Why", why_t[:200])] if why_t else []),
                    fix=fix, source=src)
    if not ok_t:
        return tile("backup", WARN, "No backup made yet", rows, fix=fix, source=src)
    if days_ago(ok_t, p.now) > BACKUP_OLD_DAYS:
        return tile("backup", WARN, "Last backup was %s days ago" % fmt.num(int(days_ago(ok_t, p.now))), rows,
                    fix=fix, source=src)
    return tile("backup", GOOD, "Last backup %s" % ago_text(ok_t, p.now), rows, fix=fix, source=src)


# ======================================================================== account
def check_account(p):
    signin = action("Sign-in options", "nfua-settings", "--page", "signin")
    accounts = action("User Accounts", "nfua-accounts")
    d, why = p.app_json("nfua-accounts", "--list", "--json", timeout=20)
    if d is None:
        return not_read("account", "User Accounts", why, fix=signin)
    me = d.get("me") or ""
    users = [u for u in d.get("users") or [] if isinstance(u, dict)]
    mine = next((u for u in users if u.get("name") == me or u.get("is_current_user")), {})
    auto = d.get("autologin") or {}
    auto_user = auto.get("effective_user") or ""
    nopw = [u.get("name") for u in users if u.get("password_mode") == 2 and not u.get("locked")]
    rows = [("Signed in as", mine.get("name") or me or "?"),
            ("Account type", {"administrator": "Administrator", "standard": "Standard"}.get(mine.get("type"),
                                                                                          mine.get("type") or "?")),
            ("Password", mine.get("password") or ("Set" if mine.get("password_mode") == 0 else "?")),
            ("Automatic sign-in", ("On (%s)" % auto_user) if auto_user else "Off")]
    others = [n for n in nopw if n != (mine.get("name") or me)]
    if others:
        rows.append(("Accounts without a password", ", ".join(others)))
    src = "nfua-accounts --list --json"
    if mine.get("password_mode") == 2:
        return tile("account", BAD, "Your account has no password", rows,
                    fix=action("Set a password", "nfua-accounts", "--page", "password"), more=[signin],
                    note="Anyone at this PC, and any program that asks for an administrator, gets in without one.",
                    source=src)
    if auto_user:
        return tile("account", OFF, "Automatic sign-in on (optional)", rows, fix=signin, more=[accounts],
                    note="Automatic sign-in is enabled by your choice: whoever turns the PC on gets %s's desktop. "
                         "The lock screen still asks for your password." % auto_user, source=src, tier="optional")
    if others:
        return tile("account", WARN, "%s without a password" % plural(len(others), "account"), rows, fix=accounts,
                    source=src)
    return tile("account", GOOD, "Password set, automatic sign-in off", rows, fix=signin, more=[accounts], source=src)
