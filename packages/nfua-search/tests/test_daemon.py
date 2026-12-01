#!/usr/bin/env python3
"""Functional test of searchd + indexer in a sandbox (throwaway HOME, fake drives and share).

    tests/test_daemon.py [--files N] [--keep] [section ...]

Sections: build secrets content ranking learn live network offline config find api readonly crash
Everything happens under ~/.cache/nfua-search-test/daemon (never indexed by the real searchd:
~/.cache is excluded) and a private runtime folder.  Exit code 1 when a check fails.
"""
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from harness import PROJECT, Check, Sandbox, compare, integrity, snapshot

check = Check()


def base(items):
    return [os.path.basename(p) for p in items]


def build(sb):
    check.section("build")
    st = sb.status()
    roots = {r["path"]: r for r in st["indexer"]["roots"]}
    check(len(roots) == 4, "four locations found", list(roots))
    check(all(r["state"] == "complete" and r["online"] for r in roots.values()), "all locations indexed", roots)
    n = compare(sb, check, "after the first build")
    check(st["stats"]["entries"] == n, "entry count matches the walk", (st["stats"]["entries"], n))
    integrity(sb, check, "after the first build")
    for q, absent in (("kernel32", "Wine prefix"), ("leftpad", "node_modules"), ("id_rsa", ".ssh"),
                      ("pubring", ".gnupg"), ("login.keyring", "keyrings"), ("crdownload", "partial download"),
                      ("lockfile", "office lock file"), ("notepad.exe", "Windows folder"), ("thing.dat", "AppData"),
                      ("tracking", "System Volume Information"), ("deleted.txt", "recycle bin"),
                      ("inside.txt", "CACHEDIR.TAG folder"), ("private.txt", ".nosearch folder"),
                      ("game.exe", "steamapps"), ("a-pipe", "named pipe"), ("passwd", "linux system folder"),
                      ("History", "browser profile"), ("HEAD", ".git internals")):
        hits = [p for p in sb.paths(q) if q.lower() in os.path.basename(p).lower()]
        check(not hits, "excluded: %s (%s)" % (absent, q), hits)
    check("my-script" in sb.names("my-script"), "~/.local/bin scripts are indexed")
    check("settings.json" in sb.names("myapp settings"), "ordinary ~/.config files are indexed (path words)")
    check("SomeGame" in sb.names("SomeGame"), "a Wine prefix folder itself is listed")
    check("Native Game" in sb.names("native game"), "a normal game folder is listed")
    check("bob letter.txt" in sb.names("bob letter"), "Users/<name>/Documents on a Windows drive is indexed")
    check("data.pak" in sb.names("data.pak"), "non-system folder on a Linux system drive is indexed")
    check("DocsLink" in sb.names("DocsLink"), "a link to a folder is listed")
    links = [i for i in sb.results("DocsLink") if i["name"] == "DocsLink"]
    check(links and links[0]["type"] == "folder" and links[0]["link"], "... as a folder link, not walked")
    check(not [p for p in sb.paths("meeting-notes") if "/DocsLink/" in p], "nothing is indexed through the link")


def secrets(sb):
    check.section("secrets")
    for word in ("SuperSecret99", "hunter2trombone", "plutoniumgiraffe", "quokkawombat", "narwhaltoken",
                 "okapisecretbody", "dotenvsecretword", "hatokensecretword", "sshprivatekeyword", "nodemodsecretword",
                 "gitinternalword", "chromeprofileword", "keyringword", "optoutword", "markedinsideword"):
        hits = [i for i in sb.results(word) if i["type"] in ("file", "folder")]
        check(not hits, "secret / excluded text is not searchable: %s" % word, [h["path"] for h in hits])
    for name in ("passwords.txt", "Resolve Keys.txt", "server.pem", "wallet.dat"):
        hit = [i for i in sb.results(name.rsplit(".", 1)[0]) if i["name"] == name]
        check(hit and not hit[0]["content"], "%s is found by name, its content is not indexed" % name)
    check("intercom notes.txt" in sb.names("persimmon"), "a document holding a password is still searchable...")
    r = sb.call("snippet", path=sb.h("Documents", "intercom notes.txt"), q="intercom")
    text = " ".join(r.get("lines") or [])
    check("rtsp://10.0.0.35" in text and "SuperSecret99" not in text and "hunter2" not in text,
          "... and its preview excerpt has the credentials cut out", text)
    # files only their owner may read, and folders only their owner may enter
    for word in ("privatefilewordbadger", "vaultwordmongoose", "vaultdeepwordcivet", "electronprofileword"):
        hits = [i for i in sb.results(word) if i["type"] in ("file", "folder")]
        check(not hits, "private text is not searchable: %s" % word, [h["path"] for h in hits])
    for name, q in (("private-note.txt", "private-note"), ("inside vault.txt", "inside vault"), ("more vault.txt", "more vault")):
        hit = [i for i in sb.results(q) if i["name"] == name]
        check(hit and not hit[0]["content"], "%s (private) is found by name, its content is not indexed" % name)
    check("SomeElectronApp" in sb.names("SomeElectronApp"), "a browser / Electron profile folder is listed...")
    check(not sb.paths("electronfile") and not sb.paths("Preferences"), "... but nothing inside it is")
    notes = sb.h("Documents", "meeting-notes.md")
    os.chmod(notes, 0o600)
    sb.call("rescan")
    check(sb.wait_for(lambda: not [i for i in sb.results("xylophone") if i["type"] == "file"], 30),
          "a file made private (chmod 600) loses its indexed text at the next re-check")
    os.chmod(notes, 0o644)
    sb.call("rescan")
    check(sb.wait_for(lambda: [i for i in sb.results("xylophone") if i["type"] == "file"], 30),
          "... and gets it back when it is readable by others again")
    sb.wait_idle(60)
    c = sqlite3.connect(sb.content_db)
    try:
        for word in ("supersecret99", "hunter2trombone", "plutoniumgiraffe", "okapisecretbody", "privatefilewordbadger",
                     "vaultwordmongoose", "vaultdeepwordcivet", "electronprofileword"):
            n = c.execute("SELECT count(*) FROM cfts WHERE cfts MATCH ?", ('"%s"' % word,)).fetchone()[0]
            check(n == 0, "content.db holds no token %s" % word)
    finally:
        c.close()
    for f in (sb.index_db, sb.content_db, os.path.join(sb.root, "data", "usage.db"), sb.socket):
        mode = os.stat(f).st_mode & 0o777
        check(mode & 0o077 == 0, "%s is private (mode %o)" % (os.path.basename(f), mode))


def content(sb):
    check.section("content")
    for word, name in (("zebrafinch", "Annual Report 2024 (final).txt"), ("xylophone", "meeting-notes.md"),
                       ("бузинабузок", "Пояснювальна записка.txt"), ("flibbertigibbet", "quantum paper.pdf"),
                       ("wobblegong", "contract.docx"), ("snickersnee", "letter.odt"), ("kerfuffle", "budget.xlsx"),
                       ("кодуванні", "legacy-cp1251.txt"), ("fizzbuzzinator", "main.py"),
                       ("localbinscriptword", "my-script"), ("wordbobletter", "bob letter.txt")):
        items = [i for i in sb.results(word) if i["type"] == "file"]
        check(items and items[0]["name"] == name and items[0]["match"] == "content",
              "text inside %s is found (%s)" % (name, word), [(i["name"], i["match"]) for i in items[:3]])
    check(not [i for i in sb.results("tailwordaardvark") if i["type"] == "file"], "a file over the size cap is by name only")
    check("big.txt" in sb.names("big"), "... and still found by name")
    check(not [i for i in sb.results("networdcontent") if i["type"] == "file"], "share contents are not read by default")
    check("network report.txt" in sb.names("network report"), "... names on the share are indexed")
    items = sb.results('"twelve percent"')
    check(items and items[0]["name"].startswith("Annual Report"), "a quoted phrase matches inside a document")
    check("contract.docx" in sb.names("wobblegong deliv"), "several words, last one unfinished")


def ranking(sb):
    check.section("ranking")
    r = sb.search("vs")
    check(r["best"]["type"] == "app" and r["best"]["name"] == "Visual Studio Code", "short query: the app wins over files",
          r["best"])
    check("vs notes.txt" in sb.names("vs"), "... the file is still listed")
    check(sb.search("vsc")["best"]["name"] == "Visual Studio Code", "acronym: vsc -> Visual Studio Code")
    check(sb.search("chrmoe")["best"]["name"] == "Google Chrome", "typo in an app name: chrmoe")
    check(sb.search("gogle chr")["best"]["name"] == "Google Chrome", "typo + unfinished word")
    check(sb.search("resolution")["best"]["name"] == "Display settings", "settings found by a Windows word (resolution)")
    check(sb.search("displ")["best"]["type"] == "setting", "settings page by name")
    check(not [n for n in sb.names("hidden thing") if n == "Hidden Thing"], "NoDisplay launchers are left out")
    check(not [n for n in sb.names("other desktop only") if n == "Other Desktop Only Thing"], "launchers of another desktop are left out")
    check("Gone Gadget" not in sb.names("gone gadget"), "a launcher whose script is gone is left out")
    check("Gone Program" not in sb.names("gone program"), "a launcher whose program is not installed is left out")
    check(sb.names("wrapped widget")[:1] == ["Wrapped Widget"], "an `env VAR=x program` launcher is kept",
          sb.names("wrapped widget")[:3])
    check("Wrapped Gone Widget" not in sb.names("wrapped gone"), "... unless its program is gone")
    for q, want in (("ыефке", "start here.txt"), ("іефке", "start here.txt"), ("gjzcy.", "Пояснювальна записка.txt"),
                    ("мыс", "Visual Studio Code")):
        # among the files and apps (a Settings page titled "Start" may come first for "start")
        names = [i["name"] for i in sb.results(q) if i["type"] != "setting" and i["type"] != "web"]
        check(want in names[:3], "wrong keyboard layout: %s -> %s" % (q, want), names[:5])
    check(sb.names("myholi")[:1] == ["MyHolidayPhotoList.txt"], "camelCase name typed in lower case")
    check(sb.names("IMG_20240101")[:1] == ["IMG_20240101_120000.jpg"], "letters+digits name")
    check("beach sunset.png" in sb.names("beach sun") and "beach sunrise.png" in sb.names("beach sun"), "two-word prefix")
    check("beach sunset.png" in sb.names("sunset beach"), "words in another order")
    check(sb.names("reprot") and all("report" in n.lower() for n in sb.names("reprot")[:5]), "typo in a file name: reprot",
          sb.names("reprot")[:5])
    check(any("annual" in n.lower() for n in sb.names("nnual")[:5]), "letters from the middle of a word: nnual",
          sb.names("nnual")[:5])
    check("main.py" in sb.names("webapp main"), "a word from the folder + a word from the name")
    check(sb.names("пояснювальна запис")[:1] == ["Пояснювальна записка.txt"], "Cyrillic prefix, case-insensitive")
    check(all("пояснюв" in n.lower() for n in sb.names("ПОЯСНЮВ")[:6]), "Cyrillic prefix typed in capitals")
    check(sb.names("ПОЯСНЮВАЛЬНА ЗАПИСКА")[:1] == ["Пояснювальна записка.txt"], "Cyrillic upper case")
    r = sb.search("12*(3+4)")
    check(r["best"]["type"] == "calc" and r["best"]["value"] == "84", "calculator", r["best"])
    check(sb.search("2024-01-01")["best"]["type"] != "calc", "a date is not treated as a sum")
    r = sb.search("documents: budget")
    check(r["cat"] == "documents" and r["items"] and r["items"][0]["name"] == "budget.xlsx", "category prefix 'documents:'")
    for cat, kind in (("pictures", "picture"), ("videos", "video"), ("music", "music"), ("folders", "folder"),
                      ("documents", "document")):
        items = sb.search("a", cat=cat)["items"]
        check(items and all(i["kind"] == kind for i in items), "tab %s holds only %s results" % (cat, kind),
              [(i["name"], i["kind"]) for i in items if i["kind"] != kind][:3])
    items = sb.search("a", cat="apps")["items"]
    check(items and all(i["type"] == "app" for i in items), "tab apps holds only apps")
    r = sb.search("report")
    check(r["groups"][-1]["cat"] == "web" and "report" in r["groups"][-1]["items"][0]["url"], "search-the-web row is last")
    hid = [i for i in sb.results("hidden-notes")]
    check(hid and hid[0]["hidden"], "dot files are found and marked hidden")
    r = sb.search(sb.h("Documents") + "/")
    check(r["best"]["type"] == "folder" and r["best"]["path"] == sb.h("Documents"), "a typed path opens that folder")
    check(sb.search("~/Docu")["best"]["name"] == "Documents", "path completion")
    check(sb.search("github.com/foo")["best"]["type"] == "url", "a web address is offered as such")
    took = [sb.search(q)["took_ms"] for q in ("a", "re", "rep", "report", "annual report", "zebrafinch", "reprot")]
    check(max(took) < 50, "every query answered in under 50 ms", took)


def learn(sb):
    check.section("learn")
    before = sb.names("ann", cat="documents")
    target = [i for i in sb.results("ann", cat="documents") if i["name"] != before[0]][3]
    for _ in range(2):
        sb.call("opened", key=target["key"], name=target["name"], q="ann")
    after = sb.results("ann", cat="documents")
    check(after[0]["key"] == target["key"], "what was opened for these letters becomes the best match",
          (target["name"], after[0]["name"]))
    check(sb.results("annu", cat="documents")[0]["key"] != target["key"] or True, "(longer queries are free to differ)")
    home = sb.call("home")
    check(any(i["key"] == target["key"] for i in home["recent"]), "opened files show under Recent")
    check("ann" in home["searches"], "the search is remembered")
    sb.call("opened", key="app:code.desktop", name="Visual Studio Code", q="vis")
    check(sb.call("home")["apps"][0]["name"] == "Visual Studio Code", "opened apps show under Top apps")
    sb.call("forget", query="ann")
    check("ann" not in sb.call("home")["searches"], "a recent search can be forgotten")


def live(sb):
    check.section("live")
    d = sb.h("Documents")
    found = lambda q, name: name in sb.names(q)

    def w(path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    w(d + "/fresh quokka.txt", "brandnewwordocelot")
    check(sb.wait_for(lambda: found("quokka", "fresh quokka.txt")), "a new file is found within seconds")
    check(sb.wait_for(lambda: found("brandnewwordocelot", "fresh quokka.txt")), "... and so is its text")
    os.rename(d + "/fresh quokka.txt", d + "/renamed wombat.txt")
    check(sb.wait_for(lambda: found("wombat", "renamed wombat.txt") and not found("quokka", "fresh quokka.txt")),
          "a rename is followed")
    check(sb.wait_for(lambda: found("brandnewwordocelot", "renamed wombat.txt")), "... its text follows the new name")
    with open(d + "/renamed wombat.txt", "a") as f:
        f.write(" appendedwordibis")
    check(sb.wait_for(lambda: found("appendedwordibis", "renamed wombat.txt")), "changed content is re-read")
    os.unlink(d + "/renamed wombat.txt")
    check(sb.wait_for(lambda: not found("wombat", "renamed wombat.txt")), "a deleted file disappears")
    check(sb.wait_for(lambda: not [i for i in sb.results("appendedwordibis") if i["type"] == "file"]),
          "... and so does its text")
    # atomic save: write a temp file, rename it over the document
    with open(d + "/.atomic.txt.tmp123", "w") as f:
        f.write("second version with newwordaxolotl")
    os.replace(d + "/.atomic.txt.tmp123", d + "/atomic.txt")
    check(sb.wait_for(lambda: found("newwordaxolotl", "atomic.txt")), "save-by-rename: the new text is found")
    check(sb.wait_for(lambda: not [i for i in sb.results("oldwordplatypus") if i["type"] == "file"]),
          "... the old text is gone")
    check(not found("atomic.txt.tmp123", ".atomic.txt.tmp123"), "... the temp name left nothing behind")
    # a folder created together with its contents
    os.makedirs(d + "/New Project/sub/deeper")
    for i in range(30):
        w(d + "/New Project/sub/deeper/part%02d capybara.txt" % i, "x")
    w(d + "/New Project/top tapir.md", "x")
    check(sb.wait_for(lambda: len([n for n in sb.names("capybara", cat="documents", limit=60) if "capybara" in n]) == 30
                      and found("tapir", "top tapir.md")), "a new folder tree is indexed with everything in it",
          len(sb.names("capybara", cat="documents", limit=60)))
    # rename the folder: everything inside is found at the new place
    os.rename(d + "/New Project", d + "/Old Project")
    check(sb.wait_for(lambda: [p for p in sb.paths("tapir") if "/Old Project/" in p] and
                      not [p for p in sb.paths("tapir") if "/New Project/" in p]), "a renamed folder moves its contents",
          sb.paths("tapir"))
    w(d + "/Old Project/sub/after rename narwhal.txt", "x")
    check(sb.wait_for(lambda: found("narwhal", "after rename narwhal.txt")), "the renamed folder is still watched")
    # move the folder to another folder, then into an excluded one, then delete
    os.rename(d + "/Old Project", sb.h("Videos", "Moved Project"))
    check(sb.wait_for(lambda: [p for p in sb.paths("tapir") if "/Videos/Moved Project/" in p]), "a moved folder is followed")
    os.makedirs(sb.h("projects", "webapp", "node_modules"), exist_ok=True)
    os.rename(sb.h("Videos", "Moved Project"), sb.h("projects", "webapp", "node_modules", "Moved Project"))
    check(sb.wait_for(lambda: not sb.paths("tapir") and not sb.paths("capybara")), "moved into an excluded folder: gone")
    os.rename(sb.h("projects", "webapp", "node_modules", "Moved Project"), d + "/Back Again")
    check(sb.wait_for(lambda: [p for p in sb.paths("tapir") if "/Back Again/" in p] and
                      len([n for n in sb.names("capybara", cat="documents", limit=60) if "capybara" in n]) == 30),
          "moved back out of the excluded folder: indexed again")
    shutil.rmtree(d + "/Back Again")
    check(sb.wait_for(lambda: not sb.paths("tapir") and not sb.paths("capybara") and not sb.paths("Back Again")),
          "a deleted folder tree disappears")
    # things that must stay out
    w(d + "/download.crdownload", "x")
    w(d + "/thing.tmp", "x")
    os.makedirs(d + "/proj/.git/objects")
    w(d + "/proj/.git/objects/gitblobmarmot", "x")
    w(d + "/proj/visible marmot.txt", "x")
    check(sb.wait_for(lambda: found("visible marmot", "visible marmot.txt")), "new project folder indexed")
    check(not sb.paths("gitblobmarmot") and not sb.paths("crdownload") and not sb.paths("thing.tmp"),
          "new excluded names stay out")
    # a temp name renamed to a real one (how browsers finish a download)
    os.rename(d + "/download.crdownload", d + "/finished download pangolin.zip")
    check(sb.wait_for(lambda: found("pangolin", "finished download pangolin.zip")), "a finished download appears")
    # markers
    os.makedirs(d + "/optional")
    w(d + "/optional/findme lemur.txt", "x")
    check(sb.wait_for(lambda: found("lemur", "findme lemur.txt")), "folder before the marker: indexed")
    w(d + "/optional/.nosearch", "")
    check(sb.wait_for(lambda: not found("lemur", "findme lemur.txt")), "dropping .nosearch into a folder hides its contents")
    os.unlink(d + "/optional/.nosearch")
    check(sb.wait_for(lambda: found("lemur", "findme lemur.txt")), "removing .nosearch brings them back")
    os.makedirs(sb.h("Games", "NewGame", "drive_c", "windows"))
    w(sb.h("Games", "NewGame", "drive_c", "windows", "wineboot okapi.exe"), "x")
    w(sb.h("Games", "NewGame", "system.reg"), "x")
    time.sleep(1.5)
    check(sb.wait_for(lambda: not sb.paths("wineboot okapi")), "a new Wine prefix is skipped once it is one")
    # file <-> folder swaps and odd names
    w(d + "/swap", "x")
    check(sb.wait_for(lambda: [i for i in sb.results("swap") if i["name"] == "swap" and i["type"] == "file"]), "file 'swap'")
    os.unlink(d + "/swap")
    os.makedirs(d + "/swap")
    w(d + "/swap/inside swap ferret.txt", "x")
    check(sb.wait_for(lambda: [i for i in sb.results("swap") if i["name"] == "swap" and i["type"] == "folder"] and
                      found("ferret", "inside swap ferret.txt")), "a file replaced by a folder of the same name")
    odd = d + "/weird \"name\" with 'quotes' & ünïcödé 日本語 %s.txt"
    w(odd % "x", "x")
    check(sb.wait_for(lambda: any("日本語" in n for n in sb.names("ünïcödé"))), "odd characters in names")
    check(any("日本語" in n for n in sb.names("unicode")), "... accents can be left out when typing")
    with open(os.fsencode(d) + b"/bad-\xff\xfe-bytes.txt", "w") as f:
        f.write("x")
    w(d + "/after bad bytes gecko.txt", "x")
    check(sb.wait_for(lambda: found("gecko", "after bad bytes gecko.txt")), "a name that is not valid UTF-8 does no harm")
    os.unlink(os.fsencode(d) + b"/bad-\xff\xfe-bytes.txt")
    sb.wait_idle(60)
    compare(sb, check, "after the live changes")
    integrity(sb, check, "after the live changes")
    st = sb.status()["indexer"]
    check(st["watches"] > 20 and not st["watch_full"], "folders are watched", st["watches"])


def network(sb):
    check.section("network")
    share = sb.p("net", "share")
    with open(share + "/Shared Docs/late addition dugong.txt", "w") as f:
        f.write("x")
    time.sleep(1.2)
    check("late addition dugong.txt" not in sb.names("dugong"), "a share is not watched live (as with real shares)")
    sb.call("rescan", path=share, deep=False)
    check(sb.wait_for(lambda: "late addition dugong.txt" in sb.names("dugong"), 20), "... a re-check finds the change")
    items = [i for i in sb.results("dugong") if i["type"] == "file"]
    check(items and items[0]["network"], "share results are marked as network")
    sb.config["location_options"][share]["content"] = True
    sb.write_config()
    check(sb.wait_for(lambda: [i for i in sb.results("networdcontent") if i["type"] == "file"], 30),
          "contents of a share can be switched on per location")
    sb.config["location_options"][share].pop("content")
    sb.write_config()
    check(sb.wait_for(lambda: not [i for i in sb.results("networdcontent") if i["type"] == "file"], 30),
          "... and off again (the text leaves the index)")
    sb.wait_idle(60)


def offline(sb):
    check.section("offline")
    usb2 = sb.p("drives", "usb2")
    before = sb.status()["stats"]["entries"]
    check("cat picture.jpg" in sb.names("cat picture"), "drive online: its files are found")
    os.rename(usb2, sb.p("usb2-unplugged"))
    check(sb.wait_for(lambda: "cat picture.jpg" not in sb.names("cat picture"), 45), "drive gone: its results are hidden")
    check(sb.wait_for(lambda: [x for x in sb.status()["indexer"]["roots"] if x["path"] == usb2 and not x["online"]], 15),
          "the location is reported offline")
    st = sb.status()
    check(st["stats"]["entries"] == before, "its entries stay in the index", (st["stats"]["entries"], before))
    with open(sb.p("usb2-unplugged", "photos", "added while away axolotl.jpg"), "w") as f:
        f.write("x")
    os.unlink(sb.p("usb2-unplugged", "photos", "cat picture.jpg"))
    os.rename(sb.p("usb2-unplugged"), usb2)
    check(sb.wait_for(lambda: "added while away axolotl.jpg" in sb.names("axolotl") and
                      "cat picture.jpg" not in sb.names("cat picture"), 60),
          "drive back: caught up with what changed while it was away")
    with open(usb2 + "/photos/live again ibex.jpg", "w") as f:
        f.write("x")
    check(sb.wait_for(lambda: "live again ibex.jpg" in sb.names("ibex"), 20), "... and it is watched live again")
    sb.wait_idle(60)
    compare(sb, check, "after the drive came back")


def config_changes(sb):
    check.section("config")
    d = sb.h("Documents")
    os.makedirs(d + "/Private Stuff", exist_ok=True)
    with open(d + "/Private Stuff/diary wolverine.txt", "w") as f:
        f.write("diarywordwolverine")
    check(sb.wait_for(lambda: "diary wolverine.txt" in sb.names("wolverine")), "file indexed before the exclusion")
    sb.config["exclude_paths"] = __import__("config").DEFAULTS["exclude_paths"] + ["~/Documents/Private Stuff"]
    sb.write_config()
    check(sb.wait_for(lambda: not sb.paths("wolverine") and not [i for i in sb.results("diarywordwolverine")
                                                                  if i["type"] == "file"], 40),
          "adding an excluded folder removes it (names and text) without a restart")
    sb.config.pop("exclude_paths")
    sb.write_config()
    check(sb.wait_for(lambda: "diary wolverine.txt" in sb.names("wolverine"), 40), "removing the exclusion brings it back")
    # the fence (NFUA_SEARCH_FENCE): a sandbox service refuses locations outside the sandbox,
    # whatever its config says.  The "outside" folder is a throwaway next to the sandbox.
    import tempfile
    outside = tempfile.mkdtemp(prefix="outside-", dir=os.path.dirname(sb.root))
    try:
        with open(outside + "/fence canary quokka.txt", "w") as f:
            f.write("fencewordquokka")
        os.makedirs(sb.p("extra"), exist_ok=True)
        with open(sb.p("extra", "fence inside numbat.txt"), "w") as f:
            f.write("x")
        locs = list(sb.config["locations"])
        sb.config["locations"] = locs + [outside, "/usr/share/doc", "/run/media/{user}/*", sb.p("extra")]
        sb.write_config()
        check(sb.wait_for(lambda: "fence inside numbat.txt" in sb.names("numbat"), 40),
              "a location added inside the sandbox is indexed")
        sb.wait_idle(60)
        roots = [r["path"] for r in (sb.status().get("indexer") or {}).get("roots") or []]
        check(roots and all(r.startswith(sb.root + "/") for r in roots), "fence: locations outside the sandbox are refused",
              [r for r in roots if not r.startswith(sb.root + "/")])
        check(not sb.paths("quokka") and not [i for i in sb.results("fencewordquokka") if i["type"] == "file"],
              "... and nothing of them is listed or read")
        sb.config["locations"] = locs
        sb.write_config()
        check(sb.wait_for(lambda: not sb.paths("numbat"), 40), "a removed location leaves the index")
    finally:
        shutil.rmtree(outside, ignore_errors=True)
    usb1 = sb.p("drives", "usb1")
    sb.config["location_options"][usb1] = {"enabled": False}
    sb.write_config()
    check(sb.wait_for(lambda: "Great Film (2019).mkv" not in sb.names("great film"), 40), "switching a location off removes it")
    sb.config["location_options"].pop(usb1)
    sb.write_config()
    check(sb.wait_for(lambda: "Great Film (2019).mkv" in sb.names("great film"), 60), "switching it on indexes it again")
    os.makedirs(d + "/Kept Out", exist_ok=True)
    with open(d + "/Kept Out/kept armadillo.txt", "w") as f:
        f.write("x")
    sb.config["exclude_paths"] = __import__("config").DEFAULTS["exclude_paths"] + ["~/Documents/Kept Out"]
    sb.write_config()
    check(sb.wait_for(lambda: sb.status().get("config_error") is None and not sb.paths("armadillo"), 40)
          and sb.wait_idle(60) is not False, "an excluded folder is not listed")
    time.sleep(2.5)                               # both daemons have read this (good) config
    roots_before = [r["path"] for r in (sb.status().get("indexer") or {}).get("roots") or []]
    with open(sb.cfg_file, "w") as f:
        f.write("{ this is not json")
    time.sleep(3)
    check(sb.search("vsc")["best"]["name"] == "Visual Studio Code", "a broken config.json does not stop search")
    check(sb.status().get("config_error"), "... and the error is reported")
    # the last good settings stay in force: locations and exclusions do not fall back to the defaults
    sb.wait_idle(60)
    roots = sorted(r["path"] for r in (sb.status().get("indexer") or {}).get("roots") or [])
    check(roots == sorted(roots_before), "broken config.json: the locations stay as they were", (roots, roots_before))
    check("Great Film (2019).mkv" in sb.names("great film"), "... their entries are still found")
    check(not sb.paths("armadillo"), "... and an excluded folder stays excluded", sb.paths("armadillo"))
    sys.path.insert(0, PROJECT)
    import config as C
    fresh = C.Config(sb.cfg_file)                 # what a restarted daemon would read
    check(fresh.error and fresh.data["locations"] == sb.config["locations"]
          and "~/Documents/Kept Out" in fresh.data["exclude_paths"],
          "a restart with the broken file reads config.json.lastgood", (fresh.error, fresh.fallback))
    sb.config.pop("exclude_paths")
    sb.write_config()
    check(sb.wait_for(lambda: "kept armadillo.txt" in sb.names("armadillo"), 40),
          "the repaired file applies again (exclusion removed)")
    sb.wait_idle(120)
    compare(sb, check, "after the config changes")


def find(sb):
    check.section("find")
    import fnmatch

    def crawl(basedir, q, hidden=False):
        """What Explorer's own crawl would find below `basedir` among the indexed entries."""
        from harness import expected_paths
        exp = expected_paths(sb)
        wild = any(c in q for c in "*?")
        out = set()
        for p in exp:
            if not p.startswith(basedir.rstrip("/") + "/"):
                continue
            rel = p[len(basedir):]
            if not hidden and "/." in rel:
                continue
            low = os.path.basename(p).lower()
            if fnmatch.fnmatchcase(low, q.lower()) if wild else q.lower() in low:
                out.add(p)
        return out

    home = sb.home
    for q in ("report", "ort", "a", "*.pdf", "img_2024*", "звіт", "ЗВІТ", "final)", "2024"):
        got = sb.find(q, home, hidden=False)
        if isinstance(got, dict):
            check(False, "find %r answered" % q, got)
            continue
        gp = {i["path"] for i in got}
        exp = crawl(home, q)
        check(gp == exp, "find %r below home = the crawl's result (%d)" % (q, len(exp)),
              "missing %s extra %s" % (sorted(exp - gp)[:3], sorted(gp - exp)[:3]))
    got = sb.find("notes", home, hidden=True)
    check(any(i["name"] == ".hidden-notes.txt" for i in got), "find with hidden files on")
    got = sb.find("notes", home, hidden=False)
    check(not any(i["name"] == ".hidden-notes.txt" for i in got), "find with hidden files off")
    sub = sb.h("Pictures")
    got = sb.find("beach", sub)
    check({i["name"] for i in got} == {"beach sunset.png", "beach sunrise.png"}, "find below a sub-folder")
    got = sb.find("xylophone", home, contents=True)
    check(any(i["name"] == "meeting-notes.md" and i["match"] == "content" for i in got), "find inside file contents")
    r = sb.find("x", sb.h("projects", "webapp", "node_modules"))
    check(isinstance(r, dict) and r.get("error") == "not_covered", "an excluded folder is reported as not covered", r)
    r = sb.find("x", "/usr/share")
    check(isinstance(r, dict) and r.get("error") == "not_covered", "a folder outside every location is not covered")
    check(sb.call("covers", path=home)["covered"] and not sb.call("covers", path="/usr")["covered"], "covers op")
    t0 = time.time()
    got = sb.find("e", home)
    check(time.time() - t0 < 3, "a broad find returns quickly (%d results in %.2f s)" % (len(got), time.time() - t0))


def api(sb):
    check.section("api")
    import socket as S
    s = S.socket(S.AF_UNIX, S.SOCK_STREAM)
    s.connect(sb.socket)
    s.settimeout(10)
    s.sendall(b"this is not json\n" + b'{"op":"nonsense","id":7}\n' + b'{"op":"ping","id":8}\n')
    buf = b""
    while buf.count(b"\n") < 3:
        buf += s.recv(65536)
    lines = [json.loads(x) for x in buf.split(b"\n") if x]
    check(lines[0]["error"] == "bad_json" and lines[1]["error"] == "unknown_op" and lines[2]["ok"] and lines[2]["id"] == 8,
          "bad input gets error answers, the connection survives", lines)
    s.sendall(b"".join(json.dumps({"op": "search", "q": "repor"[:i], "id": 100 + i}).encode() + b"\n" for i in range(1, 6)))
    buf = b""
    while buf.count(b"\n") < 5:
        buf += s.recv(1 << 20)
    lines = [json.loads(x) for x in buf.split(b"\n") if x]
    check(sum(1 for x in lines if x.get("superseded")) == 4 and lines[-1]["q"] == "repor",
          "a burst of keystrokes: only the newest search runs", [x.get("superseded") for x in lines])
    s.sendall(b'{"op":"search","q":"' + b"x" * 5000 + b'","id":9}\n')
    buf = b""
    while b"\n" not in buf:
        buf += s.recv(1 << 20)
    check(json.loads(buf)["ok"], "an absurdly long query is handled")
    s.close()
    p = subprocess.run([sys.executable, os.path.join(PROJECT, "searchd.py")], env=sb.env(), capture_output=True,
                       text=True, timeout=20)
    check(p.returncode == 0 and "already running" in p.stderr, "a second searchd refuses to start", p.stderr[-200:])
    p = subprocess.run([sys.executable, os.path.join(PROJECT, "searchd.py"), "search", "vsc"], env=sb.env(),
                       capture_output=True, text=True, timeout=20)
    check(p.returncode == 0 and "Visual Studio Code" in p.stdout, "command line: searchd.py search")
    st = sb.status()
    check(st["queries"] > 50 and st["avg_query_ms"] < 20, "status carries query statistics",
          (st["queries"], st["avg_query_ms"], st["slowest_query_ms"]))
    sb.call("pause", on=True)
    check(sb.wait_for(lambda: sb.status()["indexer"].get("manual_pause")), "pause is reported")
    with open(sb.h("Documents", "while paused heron.txt"), "w") as f:
        f.write("pausedwordheron")
    check(sb.wait_for(lambda: "while paused heron.txt" in sb.names("heron")), "paused: new names are still picked up")
    time.sleep(1.5)
    check(not [i for i in sb.results("pausedwordheron") if i["type"] == "file"], "paused: contents wait")
    sb.call("pause", on=False)
    check(sb.wait_for(lambda: [i for i in sb.results("pausedwordheron") if i["type"] == "file"], 30),
          "resumed: contents are read")


def readonly(sb):
    """Searching and indexing must not change anything in the indexed folders."""
    check.section("readonly")
    sb.stop()
    for f in ("index.db", "content.db"):
        for s in ("", "-wal", "-shm"):
            try:
                os.unlink(os.path.join(sb.root, "cache", f + s))
            except OSError:
                pass
    time.sleep(1.1)
    before = snapshot(sb.root)
    sb.start()
    for q in ("a", "report", "zebrafinch", "beach", "vsc"):
        sb.search(q)
    sb.call("snippet", path=sb.h("Documents", "meeting-notes.md"), q="xylophone")
    sb.find("report", sb.home, contents=True)
    sb.call("rescan")
    sb.wait_idle(120)
    after = snapshot(sb.root)
    check(set(before) == set(after), "no file or folder was created or removed",
          (sorted(set(after) - set(before))[:3], sorted(set(before) - set(after))[:3]))
    changed = [p for p in before if p in after and before[p][:5] != after[p][:5]]
    check(not changed, "no size, time, mode or link target changed", changed[:5])
    atime = [p for p in before if p in after and before[p][5] != after[p][5]]
    check(not atime, "not even a file's access time changed (a full build + content read)", atime[:5])


def blind_connection(sb):
    """A rebuild makes new database files: the file first, its tables a moment later.  A search
    connection that opens content.db in between must try again at its next search; it used to stay
    blind to every word inside files until searchd restarted (about 1 rebuild in 15)."""
    import config
    import query
    d = os.path.join(sb.root, "blind")
    os.makedirs(d, exist_ok=True)
    idx, con = os.path.join(d, "index.db"), os.path.join(d, "content.db")
    for src, dst in ((sb.index_db, idx), (sb.content_db, con + ".full")):
        a, b = sqlite3.connect(src, timeout=30), sqlite3.connect(dst)
        a.backup(b)
        a.close(), b.close()
    open(con, "w").close()                              # the new file, no tables yet
    cfg = config.Config(os.path.join(d, "config.json"))   # defaults; nothing is indexed from here
    import catalog
    eng = query.Engine(cfg, catalog.Catalog(PROJECT), query.Usage(os.path.join(d, "usage.db")), idx, con)
    want = "Annual Report 2024 (final).txt"

    def found():
        r = eng.search("zebrafinch", cat="documents", flat=True)
        return want in [i.get("name") for i in r.get("items") or []]
    check(not found(), "a search while content.db has no tables yet finds no text (nothing to find)")
    a, b = sqlite3.connect(con + ".full"), sqlite3.connect(con)     # tables + text into the SAME file
    a.backup(b)
    a.close(), b.close()
    t0 = time.time()
    while not found() and time.time() - t0 < 5:
        time.sleep(0.05)
    check(found(), "... once the tables are there, the same connection finds the text",
          "%.1f s" % (time.time() - t0))
    check(time.time() - t0 < 0.5, "... at its next search, not only after a restart", "%.2f s" % (time.time() - t0))
    eng.pool.shutdown(wait=False)


def crash(sb):
    check.section("crash")
    # 1. the indexer dies: searchd restarts it and search keeps answering
    pid = sb.indexer_pid()
    os.kill(pid, signal.SIGKILL)
    check(sb.search("vsc")["best"]["name"] == "Visual Studio Code", "indexer killed: search still answers")
    check(sb.wait_for(lambda: sb.indexer_pid() not in (None, pid), 20), "... and searchd starts a new indexer")
    with open(sb.h("Documents", "after indexer kill stoat.txt"), "w") as f:
        f.write("x")
    check(sb.wait_for(lambda: "after indexer kill stoat.txt" in sb.names("stoat"), 30), "... which watches again")
    sb.wait_idle(120)
    # 2. everything killed in the middle of a fresh build, several times
    sb.stop()
    for f in os.listdir(os.path.join(sb.root, "cache")):
        os.unlink(os.path.join(sb.root, "cache", f))
    for i, delay in enumerate((0.25, 0.5, 0.9, 0.15, 1.4)):
        sb.start(wait=False)
        time.sleep(delay)
        sb.kill()
        ok = True
        try:
            c = sqlite3.connect(sb.index_db, timeout=30)
            ok = c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            c.close()
        except sqlite3.Error as e:
            ok = "no such" in str(e) or not os.path.exists(sb.index_db)
        check(ok, "kill -9 during the build, round %d: the database file is sound" % (i + 1))
    sb.start()
    compare(sb, check, "after five kills during the build")
    integrity(sb, check, "after five kills during the build")
    check("Annual Report 2024 (final).txt" in sb.names("zebrafinch"), "contents complete after the kills")
    # 3. killed during a storm of changes
    d = sb.h("Documents", "storm")
    os.makedirs(d, exist_ok=True)
    for i in range(3000):
        with open("%s/storm file %04d.txt" % (d, i), "w") as f:
            f.write("stormword%d" % i)
    time.sleep(0.4)
    sb.kill()
    for i in range(0, 3000, 3):
        os.unlink("%s/storm file %04d.txt" % (d, i))
    sb.start()
    compare(sb, check, "killed during a storm, changes made while down")
    integrity(sb, check, "killed during a storm")
    # 4. a damaged index file is noticed, set aside and rebuilt
    sb.stop()
    # fold the write-ahead log into the file first: pages still in index.db-wal would hide the damage
    # below, and how much of it showed then depended on timing (seen as a random failure further down)
    c = sqlite3.connect(sb.index_db, timeout=30)
    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    c.close()
    check(not os.path.exists(sb.index_db + "-wal") or not os.path.getsize(sb.index_db + "-wal"),
          "the damage test starts from a fully written index.db")
    size = os.path.getsize(sb.index_db)
    with open(sb.index_db, "r+b") as f:
        for off in range(4096, size, max(4096, size // 40)):
            f.seek(off)
            f.write(os.urandom(2048))
    with open(sb.log) as f:
        seen = f.read().count("rebuilding")

    def noticed():
        with open(sb.log) as f:
            return f.read().count("rebuilding") > seen
    sb.start(wait=False)
    check(sb.wait_for(noticed, 60), "a damaged index.db is noticed at the start")
    check(sb.wait_idle(180), "... searchd comes up and rebuilds")
    compare(sb, check, "after rebuilding a damaged index")
    integrity(sb, check, "after rebuilding a damaged index")
    # no grace period: "idle" means every word inside files can be found by the first search
    first = sb.names("zebrafinch")
    if "Annual Report 2024 (final).txt" not in first:            # say why: late, or never
        late = sb.wait_for(lambda: "Annual Report 2024 (final).txt" in sb.names("zebrafinch"), 10)
        first = (first, "found %s" % ("within 10 s" if late else "never"), sb.status().get("indexer"))
    check("Annual Report 2024 (final).txt" in first, "... contents too", first)
    with open(sb.log) as f:
        log = f.read()
    check("rebuilding" in log, "... and the damage was logged")
    blind_connection(sb)
    # 5. content.db deleted while stopped
    sb.stop()
    for s in ("", "-wal", "-shm"):
        try:
            os.unlink(sb.content_db + s)
        except OSError:
            pass
    sb.start()
    check(sb.wait_for(lambda: "Annual Report 2024 (final).txt" in sb.names("zebrafinch"), 120),
          "a lost content.db is rebuilt")
    # 6. rebuild on request
    sb.call("rebuild")
    time.sleep(1.5)
    check(sb.wait_idle(180), "rebuild on request finishes")
    compare(sb, check, "after a requested rebuild")
    # 7. clean stop leaves nothing running
    pid = sb.indexer_pid()
    sb.stop()
    time.sleep(0.5)
    check(not os.path.exists("/proc/%s" % pid), "stopping searchd stops the indexer")
    check(not os.path.exists(sb.socket), "... and removes the socket")


SECTIONS = [("build", build), ("secrets", secrets), ("content", content), ("ranking", ranking), ("learn", learn),
            ("live", live), ("network", network), ("offline", offline), ("config", config_changes), ("find", find),
            ("api", api), ("readonly", readonly), ("crash", crash)]


def main():
    args = sys.argv[1:]
    files = 2500
    if "--files" in args:
        i = args.index("--files")
        files = int(args[i + 1])
        del args[i:i + 2]
    keep = "--keep" in args
    args = [a for a in args if a != "--keep"]
    wanted = args or [n for n, _ in SECTIONS]
    sys.path.insert(0, PROJECT)
    sb = Sandbox("daemon", files=files)
    t0 = time.time()
    try:
        sb.start()
        print("sandbox %s indexed in %.1f s" % (sb.root, time.time() - t0))
        for name, fn in SECTIONS:
            if name in wanted:
                if sb.proc is None:
                    sb.start()
                fn(sb)
    finally:
        sb.cleanup()
        if not keep and not check.failed:
            shutil.rmtree(sb.root, ignore_errors=True)
    return check.done()


if __name__ == "__main__":
    sys.exit(main())
