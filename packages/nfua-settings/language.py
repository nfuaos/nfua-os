"""Time & language > Language: display language, preferred languages, adding and removing languages (no Qt).

Per user (no root, takes effect at the next sign-in):
    AccountsService (org.freedesktop.Accounts.User of this user): SetLanguage(first locale),
        SetLanguages(the ordered list, where the service has it), SetFormatsLocale (Region > "for my account")
    ~/.config/environment.d/50-nfua-language.conf: LANG / LANGUAGE (and LC_* for the account's formats).
        This is what makes it real in this desktop: LightDM only passes AccountsService's language on as
        GDM_LANG, and pam_env here does not read ~/.pam_environment (no user_readenv); systemd's user
        services read environment.d, and System Properties' sign-in step (nfua-sysprop-signin, or its old name, in
        ~/.xsessionrc) exports the folder into the X session.
    Before every change the previous state (both) is kept in ~/.local/share/nfua/settings/backup/
    language.previous.json; undo() puts it back. Changes are asked on the page first (confirm + undo).

Adding / removing language files (locale + language packs) is App Installer's job:
    nfua-install --language add|remove LOCALE --plan | --run --json-progress [--accept-remove A,B]
                                                                  (only when its --help lists --language)
A language in use (display language, preferred list, a format of the session, the system, the account
or the shell-wide region file) is never offered for removal.
"""
import json
import os
import pwd
import re

import langdata
import region
import store
import sysdbus

ACCOUNTS = ("org.freedesktop.Accounts", "/org/freedesktop/Accounts", "org.freedesktop.Accounts")
USER_IFACE = "org.freedesktop.Accounts.User"
ENV_NAME = "50-nfua-language.conf"
LANG_KEYS = ("LANG", "LANGUAGE")
FORMAT_KEYS = region.FORMAT_CATEGORIES + region.DATE_CATEGORIES
INSTALLER = "nfua-install"
_support = {}


class LanguageError(Exception):
    pass


def me():
    return pwd.getpwuid(os.getuid()).pw_name


# ------------------------------------------------------------------ AccountsService
def _user_path(conn=None):
    try:
        return sysdbus.call(ACCOUNTS[0], ACCOUNTS[1], ACCOUNTS[2], "FindUserByName", "(s)", (me(),), "(o)",
                            conn=conn)[0]
    except sysdbus.BusError as e:
        raise LanguageError("AccountsService does not answer (%s)" % e)


def accounts_state():
    """{"language": 'en_US' or '', "languages": [...], "formats": 'uk_UA.UTF-8' or '', "has_languages": bool}."""
    try:
        conn = sysdbus.bus()
        p = sysdbus.props(ACCOUNTS[0], _user_path(conn), USER_IFACE, conn=conn)
    except sysdbus.BusError as e:
        raise LanguageError("AccountsService does not answer (%s)" % e)
    return {"language": p.get("Language", "") or "", "languages": list(p.get("Languages") or []),
            "formats": p.get("FormatsLocale", "") or "", "has_languages": "Languages" in p,
            "has_formats": "FormatsLocale" in p}


# ------------------------------------------------------------------ the sign-in file (environment.d)
def env_file():
    return store.config_home("environment.d", ENV_NAME)


def read_env(path=None):
    """{NAME: value} of our environment.d file ({} when there is none)."""
    out = {}
    try:
        with open(path or env_file(), encoding="utf-8") as f:
            for line in f:
                m = re.match(r'^\s*([A-Z_]+)\s*=\s*"?([^"\n]*)"?\s*$', line)
                if m and not line.lstrip().startswith("#"):
                    out[m.group(1)] = m.group(2)
    except OSError:
        pass
    return out


def _env_text(values):
    head = ("# Language and formats of this account: Settings > Time & language (nfua-settings).\n"
            "# Read at sign-in (systemd user services; the desktop through System Properties' sign-in step).\n"
            "# Delete this file to use the system's language and formats again.\n")
    order = list(LANG_KEYS) + [k for k in FORMAT_KEYS]
    keys = [k for k in order if k in values] + sorted(k for k in values if k not in order)
    return head + "".join("%s=%s\n" % (k, values[k]) for k in keys)


def _write_env(values):
    path = env_file()
    if not values:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        return
    for k, v in values.items():
        if not re.match(r"^[A-Z_]+$", k) or not re.match(r"^[A-Za-z0-9_.@:+-]*$", v or ""):
            raise LanguageError("refusing to write %s=%r" % (k, v))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(_env_text(values))
    os.replace(tmp, path)


SIGNIN_STEPS = tuple(store.names("nfua-sysprop-signin"))     # new name first, then any legacy name


def signin_step():
    """(ok, text): does the desktop session read environment.d at sign-in (System Properties' sign-in step,
    nfua-sysprop-signin, or its old name until System Properties' own wave)?"""
    try:
        with open(store.home(".xsessionrc"), encoding="utf-8", errors="replace") as f:
            rc = f.read()
    except OSError:
        rc = ""
    root = os.environ.get("NFUA_SETTINGS_ROOT", "").rstrip("/")
    packaged = (os.path.isfile(root + "/etc/X11/Xsession.d/45nfua-sysprop-signin")
                and os.access(root + "/usr/bin/nfua-sysprop-signin", os.X_OK))
    hooked = packaged or any(n in rc and os.access(store.home(".local", "bin", n), os.X_OK) for n in SIGNIN_STEPS)
    if not hooked:
        return False, ("The desktop picks this up only with System Properties' sign-in step, which is not set up: "
                       "until then only background services follow the change.")
    try:
        with open(store.app_config("nfua-sysprop", "settings.json"), encoding="utf-8") as f:
            if json.load(f).get("import_all") is False:
                return False, ("System Properties imports only its own environment file (import_all is off), "
                               "so the desktop does not follow this change; turn that on in System Properties.")
    except (OSError, ValueError, AttributeError):
        pass
    return True, "Applied at sign-in by System Properties' sign-in step."


# ------------------------------------------------------------------ the state the page shows
def session():
    """What this session runs with now: {"LANG", "LANGUAGE", LC_*...} of the environment."""
    return {k: os.environ[k] for k in LANG_KEYS + FORMAT_KEYS + ("LC_MESSAGES", "LC_ALL") if os.environ.get(k)}


def installed():
    return langdata.installed()


def _names_of_language_var(value):
    """'de_DE:de:en_US:en' -> ['de_DE', 'en_US'] (regional entries; a plain 'de' maps to an installed de_*)."""
    out = []
    inst = installed()
    for part in (value or "").split(":"):
        part = langdata.base(part)
        if not part:
            continue
        if "_" not in part.split("@")[0]:
            if any(langdata.split_name(x)[0] == part for x in out):
                continue
            match = [x for x in inst if langdata.split_name(x)[0] == part]
            if not match:
                continue
            part = match[0]
        if part not in out:
            out.append(part)
    return out


def preferred(acc=None):
    """The ordered list of languages for the next sign-in (first = display language): our file's
    LANGUAGE / LANG, else AccountsService's Languages / Language, else the system LANG."""
    env = read_env()
    lst = _names_of_language_var(env.get("LANGUAGE", ""))
    if env.get("LANG"):
        first = langdata.base(env["LANG"])
        lst = [first] + [x for x in lst if x != first]
    if lst:
        return lst
    try:
        acc = acc or accounts_state()
    except LanguageError:
        acc = {"languages": [], "language": ""}
    lst = [langdata.base(x) for x in acc.get("languages") or [] if x]
    if acc.get("language"):
        first = langdata.base(acc["language"])
        lst = [first] + [x for x in lst if x != first]
    if lst:
        return lst
    sys_lang = region.system_values().get("LANG") or os.environ.get("LANG") or "C"
    return [langdata.base(sys_lang)]


def system_language():
    return langdata.base(region.system_values().get("LANG", "") or "C")


def in_use(name):
    """[reason] why a locale may not be removed (empty = free)."""
    b = langdata.base(name)
    why = []
    sess = session()
    if langdata.base(sess.get("LANG", "")) == b:
        why.append("the display language of this session")
    if b in _names_of_language_var(sess.get("LANGUAGE", "")):
        why.append("a preferred language of this session")
    if b in preferred():
        why.append("in your preferred languages")
    if any(langdata.base(v) == b for k, v in sess.items() if k.startswith("LC_")):
        why.append("a format of this session")
    sysv = region.system_values()
    if any(langdata.base(v) == b for v in sysv.values()):
        why.append("the system language or formats (/etc/default/locale)")
    if any(langdata.base(v) == b for k, v in read_env().items()):
        why.append("your account's language or formats")
    r = region.read()
    if b in (r.get("numbers"), r.get("dates")):
        why.append("the shell apps' regional format")
    try:
        acc = accounts_state()
        if b in (langdata.base(acc["language"]), langdata.base(acc["formats"])):
            why.append("your account's language in AccountsService")
    except LanguageError:
        pass
    if b == "en_US":
        why.append("the shell's own language (its apps are written in English)")
    return sorted(set(why), key=why.index)


# ------------------------------------------------------------------ changing it (with the previous state kept)
def backup_file():
    return os.path.join(store.BACKUP_DIR(), "language.previous.json")


def previous():
    try:
        with open(backup_file(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) and "env" in d else None
    except (OSError, ValueError):
        return None


def _keep_previous(what, acc):
    os.makedirs(store.BACKUP_DIR(), exist_ok=True)
    try:
        with open(env_file(), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        text = None
    d = {"what": what, "env": text, "accounts": acc}
    tmp = backup_file() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    os.replace(tmp, backup_file())


def language_values(locales):
    """{"LANG", "LANGUAGE"} for an ordered list (first = display language)."""
    names = [langdata.base(x) for x in locales if x]
    if not names:
        raise LanguageError("the list is empty")
    first = langdata.entry(names[0])
    return {"LANG": first.full if first else langdata.base(names[0]) + ".UTF-8",
            "LANGUAGE": langdata.language_list(names)}


def plan_preferred(locales):
    """What a new list changes: {"env": new file values, "changes": [lines], "same": bool}."""
    names = [langdata.base(x) for x in locales if x]
    inst = installed()
    bad = [n for n in names if n not in inst]
    if bad:
        raise LanguageError("%s is not installed (add it first)" % langdata.english(bad[0]))
    if len(set(names)) != len(names):
        raise LanguageError("a language is in the list twice")
    old_env = read_env()
    new_env = {k: v for k, v in old_env.items() if k not in LANG_KEYS}
    sys_lang = system_language()
    if not (names == [sys_lang]):                    # the system language alone = no lines of our own
        new_env.update(language_values(names))
    old = preferred()
    changes = []
    if old[:1] != names[:1]:
        changes.append("Display language: %s → %s" % (langdata.native(old[0]), langdata.native(names[0])))
    if old != names:
        changes.append("Preferred languages: %s" % ", ".join(langdata.english(n) for n in names))
    return {"env": new_env, "changes": changes, "same": new_env == old_env and old == names, "list": names}


def _accounts_calls(names):
    first = langdata.entry(names[0])
    full = first.full if first else names[0] + ".UTF-8"
    calls = [("SetLanguage", "(s)", (full,))]
    return calls, [(langdata.entry(n).full if langdata.entry(n) else n + ".UTF-8") for n in names]


def _run_calls(conn_path, calls, done):
    """Run AccountsService calls one after the other (async); done(err)."""
    if not calls:
        done(None)
        return
    method, sig, args = calls[0]

    def next_(err, _r):
        if err:
            done("%s: %s" % (method, err))
            return
        _run_calls(conn_path, calls[1:], done)
    sysdbus.call_async(ACCOUNTS[0], conn_path, USER_IFACE, method, sig, args, next_)


def _change(what, new_env, calls, done):
    why = sysdbus.gate()
    if why:
        done(why)
        return
    try:
        acc = accounts_state()
        path = _user_path()
    except LanguageError as e:
        done(str(e))
        return
    old_env = read_env()
    try:
        old_text = open(env_file(), encoding="utf-8").read() if os.path.exists(env_file()) else None
        _keep_previous(what, acc)
        _write_env(new_env)
    except (OSError, LanguageError) as e:
        done("nothing was changed (%s)" % e)
        return

    def finished(err):
        if err:
            try:                                                        # roll the file back
                if old_text is None:
                    _write_env({})
                else:
                    with open(env_file(), "w", encoding="utf-8") as f:
                        f.write(old_text)
            except OSError:
                pass
            done("%s; the sign-in file was put back" % err)
            return
        store.log_change(what, old_env, new_env, store.tilde(env_file()) + " + AccountsService")
        done(None)
    _run_calls(path, calls(acc), finished)


def set_preferred(locales, done):
    """Write the list (first = display language) for the next sign-in. done(err or None)."""
    try:
        p = plan_preferred(locales)
    except LanguageError as e:
        done(str(e))
        return
    names = p["list"]

    def calls(acc):
        c, fulls = _accounts_calls(names)
        if acc.get("has_languages"):
            c.append(("SetLanguages", "(as)", (fulls,)))
        return c
    _change("display language", p["env"], calls, done)


def plan_formats(numbers, dates):
    """The account's formats (Region > for my account): {"env", "changes", "formats"}."""
    old_env = read_env()
    new_env = {k: v for k, v in old_env.items() if k not in FORMAT_KEYS}
    have = installed()
    for value, cats in ((numbers, region.FORMAT_CATEGORIES), (dates, region.DATE_CATEGORIES)):
        if value == region.SYSTEM:
            continue
        if value not in have:
            raise LanguageError("%s is not installed" % value)
        for c in cats:
            new_env[c] = region.full(value)
    fl = numbers if numbers != region.SYSTEM else dates
    changes = ["%s: %s → %s" % (k, old_env.get(k, "(system)"), new_env.get(k, "(system)"))
               for k in FORMAT_KEYS if old_env.get(k) != new_env.get(k)]
    return {"env": new_env, "changes": changes, "formats": region.full(fl) if fl != region.SYSTEM else ""}


def set_formats(numbers, dates, done):
    try:
        p = plan_formats(numbers, dates)
    except LanguageError as e:
        done(str(e))
        return

    def calls(acc):
        if p["formats"] and acc.get("has_formats"):
            return [("SetFormatsLocale", "(s)", (p["formats"],))]
        return []
    _change("account formats", p["env"], calls, done)


def undo(done):
    """Put back the sign-in file and AccountsService's values from before the last change."""
    prev = previous()
    if not prev:
        done("there is no earlier state to put back")
        return
    why = sysdbus.gate()
    if why:
        done(why)
        return
    acc = prev.get("accounts") or {}
    calls = []
    if acc.get("language"):
        calls.append(("SetLanguage", "(s)", (acc["language"],)))
    if acc.get("has_languages"):
        calls.append(("SetLanguages", "(as)", (list(acc.get("languages") or []),)))
    if acc.get("has_formats") and acc.get("formats"):
        calls.append(("SetFormatsLocale", "(s)", (acc["formats"],)))
    try:
        path = _user_path()
        old = read_env()
        if prev.get("env") is None:
            _write_env({})
        else:
            os.makedirs(os.path.dirname(env_file()), exist_ok=True)
            with open(env_file(), "w", encoding="utf-8") as f:
                f.write(prev["env"])
    except (OSError, LanguageError) as e:
        done("nothing was changed (%s)" % e)
        return

    def finished(err):
        if not err:
            store.log_change("language (undo)", old, read_env(), store.tilde(env_file()) + " + AccountsService")
            try:
                os.unlink(backup_file())
            except OSError:
                pass
        done(err)
    _run_calls(path, calls, finished)


# ------------------------------------------------------------------ App Installer: language files
def installer():
    return store.which(INSTALLER)


def installer_support():
    """(True, "") when App Installer can add / remove languages, else (False, why) for the greyed button."""
    exe = installer()
    if not exe:
        return False, "Installing languages needs App Installer (nfua-install), which is not installed."
    if exe in _support:
        return _support[exe]
    rc, out = store.run([exe, "--help"], timeout=8)
    ok = rc == 0 and "--language" in out
    _support[exe] = (ok, "" if ok else "App Installer cannot install languages yet (its --help has no --language); "
                                       "this button works once it can.")
    return _support[exe]


def install_cmd(op, name, run=False, accept=()):
    """App Installer's command (its live contract, 2026-11-19): `--language add|remove LOCALE --plan|--run
    --json-progress [--accept-remove A,B]`; JSON lines, exit 0 done, 1 failed, 3 removals to accept, 4 refused
    (kind InUse: a locale in use is never removed)."""
    if op not in ("add", "remove"):
        raise LanguageError("unknown operation %r" % op)
    e = langdata.entry(name)
    if not e:
        raise LanguageError("%s is not a language glibc knows" % name)
    cmd = [installer() or INSTALLER, "--language", op, e.full, "--run" if run else "--plan", "--json-progress"]
    if accept:
        cmd += ["--accept-remove", ",".join(accept)]
    return cmd


def json_lines(text):
    out = []
    for line in (text or "").splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict):
            out.append(d)
    return out


def failure(rc, out, err):
    """The words for a failed / refused App Installer call (its last JSON line, else stderr)."""
    last = (json_lines(out) or [{}])[-1]
    if last.get("kind") == "InUse":
        return "it is in use and is never removed (%s)" % (last.get("message") or "")
    return last.get("message") or (err or out or "nfua-install exit %d" % rc).strip().splitlines()[-1]


def plan_lines(plan):
    """Lines to show for App Installer's plan dict: locale, packages to add, packages to REMOVE (red)."""
    lines = []
    if plan.get("locale"):
        lines.append("Locale: %s%s" % (plan["locale"], "" if plan.get("generated") is None else
                                       (" (already generated)" if plan.get("generated") else " (to be generated)")))
    apt = plan.get("apt") or {}
    if apt.get("install") or plan.get("packages"):
        lines.append("Install: %s" % ", ".join(apt.get("install") or plan.get("packages")))
    if apt.get("remove"):
        lines.append("REMOVE: %s" % ", ".join(apt["remove"]))
    lines += [str(x) for x in plan.get("red") or [] if str(x) not in lines]
    if plan.get("nothing"):
        lines.append("Nothing to do: it is already %s." % ("installed" if plan.get("op") == "add" else "removed"))
    return lines


def install_plan_full(op, name):
    """{"lines", "remove": [packages the run removes], "nothing"}; LanguageError when App Installer refuses."""
    ok, why = installer_support()
    if not ok:
        raise LanguageError(why)
    if op == "remove":
        reasons = in_use(name)
        if reasons:
            raise LanguageError("%s is in use: %s" % (langdata.english(name), "; ".join(reasons)))
    rc, out, err = store.run_split(install_cmd(op, name), timeout=120)
    if rc != 0:
        raise LanguageError(failure(rc, out, err))
    js = json_lines(out)
    plan = next((d.get("plan") for d in reversed(js) if isinstance(d.get("plan"), dict)), None)
    if plan is None:                                  # an App Installer that prints plain lines
        return {"lines": [x for x in out.splitlines() if x.strip()] or ["(App Installer gave an empty plan)"],
                "remove": [], "nothing": False}
    return {"lines": plan_lines(plan) or [js[-1].get("message", "")], "remove": list((plan.get("apt") or {}).get("remove") or []),
            "nothing": bool(plan.get("nothing"))}


def install_plan(op, name):
    """App Installer's plan as lines to show; LanguageError when it refuses."""
    return install_plan_full(op, name)["lines"]
