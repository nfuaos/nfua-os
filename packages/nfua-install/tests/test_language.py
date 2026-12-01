"""`--language add|remove|list` (Settings > Time & language): the plan (support packages from
check-language-support, else the mapping; only packages apt knows), the helper's Language method (locale-gen,
/etc/locale.gen commented out, localedef --delete-from-archive), never a locale in use (/etc/default/locale,
AccountsService, this session), removals red + accepted, refusals. Stand-in locale / locale-gen / localedef /
check-language-support / apt on a fake root; stand-in helper on a private bus.
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
sys.path.insert(1, os.path.join(REPO, "service"))
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402

import busfix                                      # noqa: E402
import fixture                                     # noqa: E402
from nfua_install import client, locales           # noqa: E402

t = Checks("language")
W = tempfile.mkdtemp(prefix="nfua-install-lang-")
fx = fixture.build(W)
R = fx.root


def put(rel, text):
    p = os.path.join(R, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)


put("usr/share/i18n/SUPPORTED", "de_DE.UTF-8 UTF-8\nde_DE ISO-8859-1\nde_AT.UTF-8 UTF-8\nen_US.UTF-8 UTF-8\n"
    "en_AG UTF-8\nuk_UA.UTF-8 UTF-8\nja_JP.UTF-8 UTF-8\nfr_FR.UTF-8 UTF-8\nsr_RS@latin UTF-8\n")
put("etc/locale.gen", "# en_GB.UTF-8 UTF-8\nen_US.UTF-8 UTF-8\nuk_UA.UTF-8 UTF-8\n")
put("etc/default/locale", "LANG=en_US.UTF-8\nLC_TIME=uk_UA.UTF-8\n")
put("var/lib/AccountsService/users/somebody", "[User]\nLanguage=fr_FR.UTF-8\n")
put("standin/locales.json", json.dumps({"generated": ["en_US.utf8", "uk_UA.utf8", "fr_FR.utf8", "en_AG",
                                                      "en_AG.utf8"],
                                        "langsupport": {"de": ["language-pack-de", "hunspell-de-de"],
                                                        "uk": ["language-pack-uk"]}}))
w = fx.world()
for n, inst in (("language-pack-de", None), ("hunspell-de-de", None), ("language-pack-uk", "1-1"),
                ("language-pack-ja", None), ("fonts-noto-cjk", None)):
    w["packages"][n] = fixture.pkg(inst, "1-1", n)
fx._write(w)
fx.apply_env()
bus = busfix.start(fx)
ENV = fx.env(NFUA_INSTALL_BUS_ADDRESS=bus.address, LANG="en_US.UTF-8", LC_ALL="", LC_TIME="", LC_NUMERIC="",
             LC_MONETARY="", LC_MESSAGES="", LANGUAGE="")
helper = os.path.join(R, "usr/local/libexec/nfua-install")
os.makedirs(helper, exist_ok=True)
open(os.path.join(helper, "nfua-install-helper"), "w").write('VERSION = "1.1"\n')


def prog(*args, **env):
    e = dict(ENV)
    e.update(env)
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--language"] + list(args) + ["--json-progress"],
                       capture_output=True, text=True, env=e, timeout=120)
    rows = [json.loads(x) for x in r.stdout.splitlines() if x.startswith("{")]
    return r.returncode, rows


def gen():
    return json.load(open(os.path.join(R, "standin/locales.json")))["generated"]


try:
    t.eq(locales.normalize("de_DE", R), "de_DE.UTF-8", "de_DE -> de_DE.UTF-8 (the UTF-8 line, not ISO-8859-1)")
    t.eq(locales.normalize("de_DE.utf8", R), "de_DE.UTF-8", "de_DE.utf8 -> de_DE.UTF-8")
    t.eq(locales.normalize("en_AG.utf8", R), "en_AG", "a locale listed without codeset keeps its SUPPORTED name")
    t.eq(locales.normalize("sr_RS@latin", R), "sr_RS@latin", "a modifier")
    for bad in ("C.UTF-8", "POSIX", "de_DE; rm", "xx_YY", "../../etc"):
        try:
            locales.normalize(bad, R)
            ok = False
        except ValueError:
            ok = True
        t.ok(ok, "not a locale: %s" % bad)
    t.eq(locales.comment_out("en_US.UTF-8 UTF-8\nde_DE.UTF-8 UTF-8\n# de_DE.UTF-8 UTF-8\n", "de_DE.UTF-8"),
         ("en_US.UTF-8 UTF-8\n# de_DE.UTF-8 UTF-8\n# de_DE.UTF-8 UTF-8\n", True), "comment out the active line only")
    t.eq(locales.support_packages("ja_JP.UTF-8", run=lambda *a, **k: (_ for _ in ()).throw(OSError()))[0],
         ["fonts-noto-cjk", "hunspell-ja", "language-pack-ja"], "without check-language-support: the mapping")

    d = json.loads(subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--language", "list", "--json"],
                                  capture_output=True, text=True, env=ENV, timeout=60).stdout)
    t.eq(d["generated"], ["en_AG", "en_US.UTF-8", "fr_FR.UTF-8", "uk_UA.UTF-8"], "generated, de-duplicated", d)
    t.ok(set(d["in_use"]) == {"en_US.UTF-8", "uk_UA.UTF-8", "fr_FR.UTF-8"}, "in use: /etc/default/locale, "
         "AccountsService, this session", d["in_use"])
    t.ok("de_DE.UTF-8" in d["supported"] and "de_DE" not in d["supported"], "supported: UTF-8 ones only")

    rc, rows = prog("add", "de_DE", "--plan")
    p = rows[-1]["plan"]
    t.ok(rc == 0 and p["locale"] == "de_DE.UTF-8" and p["packages"] == ["hunspell-de-de", "language-pack-de"] and
         p["source"] == "check-language-support" and not p["generated"], "add --plan: locale + support packages", p)
    n = len(bus.polkit_calls())
    rc, rows = prog("add", "de_DE", "--run")
    t.eq(rc, 0, "add de_DE", rows[-2:])
    t.eq(bus.polkit_calls()[n]["action"], "io.github.nfuaos.install.change", "one password (the change action)")
    t.eq(len(bus.polkit_calls()) - n, 1, "... asked once for packages and locale together")
    t.ok("de_DE.utf8" in gen(), "the locale is generated (locale-gen)", gen())
    t.ok("de_DE.UTF-8 UTF-8" in open(os.path.join(R, "etc/locale.gen")).read(), "and in /etc/locale.gen")
    t.eq((fx.pkgs()["language-pack-de"]["installed"], fx.pkgs()["hunspell-de-de"]["installed"]), ("1-1", "1-1"),
         "support packages installed")
    t.ok(any(r["phase"] == "hooks" for r in rows), "after-change hooks ran")
    rc, rows = prog("add", "de_DE")
    t.ok(rc == 0 and rows[-1].get("nothing"), "adding it again: nothing to do", rows[-1:])

    rc, rows = prog("remove", "uk_UA")
    t.ok(rc == 4 and rows[-1]["kind"] == "InUse", "uk_UA in use (/etc/default/locale): never removed", rows[-1:])
    rc, rows = prog("remove", "fr_FR")
    t.ok(rc == 4 and rows[-1]["kind"] == "InUse" and "somebody" in rows[-1]["message"],
         "fr_FR in use by an account (AccountsService): never removed", rows[-1:])
    n = len(bus.polkit_calls())
    for loc, what in (("uk_UA.UTF-8", "a locale in use"), ("en_US.UTF-8", "the system language")):
        try:
            client.Client(bus.address).job("Language", {"op": "remove", "locale": loc, "packages": [],
                                                        "accept": {"remove": [], "downgrade": []}})
            e = None
        except client.ServiceError as ex:
            e = ex
        t.ok(e and e.kind == "Invalid" and "in use" in e.message, "the helper refuses %s too" % what,
             e and e.message)
    t.eq(len(bus.polkit_calls()), n, "... before any password prompt")

    rc, rows = prog("remove", "de_DE")
    t.ok(rc == 3 and sorted(rows[-1]["unaccepted"]["remove"]) == ["hunspell-de-de", "language-pack-de"],
         "remove: its packages are red and need accepting", rows[-1:])
    rc, rows = prog("remove", "de_DE", "--accept-remove", "language-pack-de,hunspell-de-de")
    t.eq(rc, 0, "remove de_DE", rows[-2:])
    t.ok("de_DE.utf8" not in gen(), "deleted from the archive (localedef)", gen())
    lg = open(os.path.join(R, "etc/locale.gen")).read()
    t.ok("# de_DE.UTF-8 UTF-8" in lg and "\nen_US.UTF-8 UTF-8" in "\n" + lg, "commented out in /etc/locale.gen, "
         "the others untouched", lg)
    t.eq(fx.pkgs()["language-pack-de"]["installed"], None, "its packages removed")

    # two locales of one language: removing one keeps the packages
    prog("add", "de_DE")
    prog("add", "de_AT")
    rc, rows = prog("remove", "de_AT", "--plan")
    t.ok(rc == 0 and rows[-1]["plan"]["packages"] == [], "de_DE stays: removing de_AT keeps the German packages",
         rows[-1:])
    rc, rows = prog("remove", "de_AT")
    t.ok(rc == 0 and "de_AT.utf8" not in gen() and fx.pkgs()["language-pack-de"]["installed"] == "1-1",
         "de_AT removed, packages kept", rows[-1:])

    rc, rows = prog("add", "de_DE", CLAUDE_X="1")
    t.ok(rc in (0, 4), "from a Claude session")
    rc, rows = prog("add", "ja_JP", CLAUDE_X="1")
    t.ok(rc == 4 and rows[-1]["kind"] == "AutomationSession", "an automation session cannot add a language", rows[-1:])
    rc, rows = prog("add", "ja_JP", "--plan", CLAUDE_X="1")
    t.eq(rc, 0, "... but can see the plan")
    rc, rows = prog("add", "xx_YY")
    t.eq(rc, 2, "an unknown locale: usage")
    rc, rows = prog("frob", "de_DE")
    t.eq(rc, 2, "an unknown action: usage")
    bus_old = busfix.start(fx, version="1.0", name="bus10")
    try:
        rc, rows = prog("add", "ja_JP", NFUA_INSTALL_BUS_ADDRESS=bus_old.address)
        t.ok(rc == 4 and rows[-1]["kind"] == "Outdated", "helper 1.0: Outdated", rows[-1:])
    finally:
        bus_old.stop()
    t.eq([c for c in fx.calls("locale-gen") if c["uid"] != os.getuid()], [], "the tools ran as the test's user only")
finally:
    bus.stop()
    fixture.remove(W)
sys.exit(t.finish())
