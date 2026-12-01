#!/usr/bin/env python3
"""Build a throwaway folder tree for the Search tests.

    gen_tree.py <dir> [--files N] [--seed S]

Everything is created under <dir> (which must not exist or must be a previous sandbox: it has to
contain the marker file .nfua-search-sandbox).  Layout:
    <dir>/home/...            the fake home (Documents, Pictures, projects, dot folders, secrets)
    <dir>/drives/usb1, usb2   two fake data drives
    <dir>/net/share           a fake share
"""
import argparse
import os
import random
import sys
import zipfile

WORDS = ("annual report budget invoice meeting notes summary draft final project plan design review holiday "
         "photo family trip summer winter backup archive music album track video movie episode season config "
         "settings readme license install setup driver update patch release build test sample example data "
         "export import contract letter resume recipe manual guide tutorial lecture homework thesis chapter "
         "screenshot wallpaper avatar logo icon banner poster cover scan receipt ticket passport insurance "
         "alpha beta gamma delta omega north south east west red green blue black white silver golden").split()
UA = ("звіт договір рахунок нотатки фото родина подорож літо зима музика фільм документ лист резюме рецепт "
      "інструкція лекція диплом розділ квитанція квиток страховка пояснювальна записка їжак ґанок").split()
EXTS = (["txt"] * 8 + ["md"] * 5 + ["py"] * 5 + ["js"] * 3 + ["json"] * 3 + ["jpg"] * 14 + ["png"] * 8 + ["mp4"] * 4 +
        ["mkv"] * 3 + ["mp3"] * 6 + ["flac"] * 2 + ["pdf"] * 4 + ["docx"] * 3 + ["xlsx"] * 2 + ["zip"] * 2 + ["c", "h", "html",
        "css", "csv", "log", "ini", "exe", "dll", "iso", "srt", "odt", "epub", "torrent", "dat", "bin", ""])
TEXT_EXT = {"txt", "md", "py", "js", "json", "c", "h", "html", "css", "csv", "log", "ini", "srt"}


def pdf_bytes(text):
    """A tiny valid PDF holding `text` (ASCII) that pdftotext can read."""
    esc = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = ("BT /F1 12 Tf 72 720 Td (%s) Tj ET" % esc).encode("latin-1", "replace")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = b"%PDF-1.4\n"
    offs = []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for o in offs:
        out += b"%010d 00000 n \n" % o
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return out


def docx_bytes(path, text):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        paras = "".join("<w:p><w:r><w:t>%s</w:t></w:r></w:p>" % p for p in text.split("\n"))
        z.writestr("word/document.xml", "<?xml version='1.0'?><w:document><w:body>%s</w:body></w:document>" % paras)


def odt_bytes(path, text):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        z.writestr("content.xml", "<office:document-content><office:body><text:p>%s</text:p></office:body></office:document-content>" % text)


def xlsx_bytes(path, cells):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/sharedStrings.xml", "<sst>%s</sst>" % "".join("<si><t>%s</t></si>" % c for c in cells))


def write(path, data=b""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))


def fixed(root):
    """The hand-made part every test relies on."""
    h = os.path.join(root, "home")
    w = lambda rel, data=b"": write(os.path.join(h, rel), data)
    w("Documents/Annual Report 2024 (final).txt", "The quarterly revenue grew by twelve percent. zebrafinch appears once here.")
    w("Documents/meeting-notes.md", "# Meeting\nDiscussed the xylophone budget and the marmalade roadmap.\n")
    w("Documents/Пояснювальна записка.txt", "Тут є слово бузинабузок і трохи тексту про звітність.")
    w("Documents/old/legacy-cp1251.txt", "Привіт, це старий файл у кодуванні".encode("cp1251"))
    write(os.path.join(h, "Documents/quantum paper.pdf"), pdf_bytes("Entanglement of flibbertigibbet qubits measured"))
    docx_bytes(os.path.join(h, "Documents/contract.docx"), "This agreement covers the wobblegong delivery.\nSecond paragraph.")
    odt_bytes(os.path.join(h, "Documents/letter.odt"), "Dear friend, the snickersnee arrived.")
    xlsx_bytes(os.path.join(h, "Documents/budget.xlsx"), ["Quarter", "Kerfuffle costs", "Total"])
    w("Documents/MyHolidayPhotoList.txt", "list of pictures")
    w("Documents/intercom notes.txt", "stream at rtsp://admin:SuperSecret99@10.0.0.35:554/live for the door intercom\n"
      "password = hunter2trombone\nbut the word persimmon is fine")
    w("Documents/passwords.txt", "bank: plutoniumgiraffe\n")
    w("Documents/Resolve Keys.txt", "license ZXCV-quokkawombat\n")
    w("Documents/server.pem", "-----BEGIN RSA PRIVATE KEY-----\nabcdnarwhaltoken\n-----END RSA PRIVATE KEY-----\n")
    w("Documents/innocent-looking.txt", "-----BEGIN OPENSSH PRIVATE KEY-----\nokapisecretbody\n-----END OPENSSH PRIVATE KEY-----\n")
    w("Documents/big.txt", ("lorem ipsum dolor " * 64 + "\n") * 2000 + "tailwordaardvark\n")      # > 1 MB: name only
    w("Documents/binary.txt", b"\x00\x01\x02\x03" * 500)
    w("Pictures/IMG_20240101_120000.jpg", b"\xff\xd8\xff\xe0jpegdata")
    w("Pictures/Summer Trip/beach sunset.png", b"\x89PNG\r\n")
    w("Pictures/Summer Trip/beach sunrise.png", b"\x89PNG\r\n")
    w("Videos/holiday movie.mkv", b"matroska")
    w("Music/Artist - Song Title.mp3", b"ID3")
    w("Downloads/setup-installer.exe", b"MZ")
    w("Downloads/archive.zip", b"PK")
    w("Downloads/half.crdownload", b"x")
    w("Downloads/~$lockfile.docx", b"x")
    w("projects/webapp/src/main.py", "def fizzbuzzinator():\n    return 42\n")
    w("projects/webapp/README.md", "Webapp readme mentioning gobbledygook.")
    w("projects/webapp/node_modules/leftpad/index.js", "module.exports = 1 // nodemodsecretword")
    w("projects/webapp/.git/config", "[core] gitinternalword")
    w("projects/webapp/.git/HEAD", "ref: refs/heads/main")
    w("projects/webapp/__pycache__/main.cpython-314.pyc", b"\x00")
    w("projects/webapp/.env", "API_KEY=dotenvsecretword")
    w(".cache/thumbnails/x.png", b"cachedthing")
    w(".ssh/id_rsa", "sshprivatekeyword")
    w(".ssh/config", "Host sshconfigword")
    w(".gnupg/pubring.kbx", b"gpg")
    w(".config/homeassistant/token", "hatokensecretword")
    w(".config/google-chrome/Default/History", b"chromeprofileword")
    w(".config/myapp/settings.json", '{"theme": "dark", "word": "configuredmyappword"}')
    w(".local/share/keyrings/login.keyring", b"keyringword")
    w(".local/bin/my-script", "#!/bin/sh\necho localbinscriptword\n")
    w(".steam/steam/steamapps/common/Game/game.exe", b"MZ")
    w("Games/SomeGame/drive_c/windows/system32/kernel32.dll", b"MZ")
    w("Games/SomeGame/system.reg", "WINE REGISTRY")
    w("Games/SomeGame/user.reg", "WINE REGISTRY")
    w("Games/Native Game/readme.txt", "native game readme wordnativegame")
    w("marked/CACHEDIR.TAG", "Signature: 8a477f597d28d172789f06886806bc55")
    w("marked/inside.txt", "markedinsideword")
    w("optout/.nosearch", "")
    w("optout/private.txt", "optoutword")
    w("Desktop/shortcut.desktop", "[Desktop Entry]\nName=Shortcut\n")
    w(".hidden-notes.txt", "hiddennotesword")
    w("Documents/start here.txt", "where to start")
    w("Documents/private-note.txt", "only for me: privatefilewordbadger")
    os.chmod(os.path.join(h, "Documents/private-note.txt"), 0o600)
    w("Vault/inside vault.txt", "vaultwordmongoose")
    w("Vault/deep/more vault.txt", "vaultdeepwordcivet")
    os.chmod(os.path.join(h, "Vault"), 0o700)
    w(".config/SomeElectronApp/Cookies", b"SQLite format 3")
    w(".config/SomeElectronApp/Preferences", '{"electronprofileword": 1}')
    w(".config/SomeElectronApp/Local Storage/leveldb/000003.log", b"x")
    w(".config/SomeElectronApp/userdata electronfile.json", '{"a": "electronprofileword"}')
    w("Documents/vs notes.txt", "versus notes")
    w("Documents/atomic.txt", "first version with oldwordplatypus")
    apps = os.path.join(root, "share", "applications")
    write(os.path.join(apps, "code.desktop"), "[Desktop Entry]\nType=Application\nName=Visual Studio Code\n"
          "GenericName=Text Editor\nExec=/usr/bin/true --unity-launch %F\nIcon=vscode\nKeywords=vscode;editor;\n"
          "Actions=new-window;\n[Desktop Action new-window]\nName=New Empty Window\nExec=/usr/bin/true --new-window %F\n")
    write(os.path.join(apps, "google-chrome.desktop"), "[Desktop Entry]\nType=Application\nName=Google Chrome\n"
          "GenericName=Web Browser\nExec=/usr/bin/true %U\nIcon=google-chrome\n")
    write(os.path.join(apps, "xfce-display-settings.desktop"), "[Desktop Entry]\nType=Application\nName=Display\n"
          "Comment=Configure screen settings and layout\nExec=xfce4-display-settings\nIcon=video-display\n"
          "Categories=XFCE;GTK;Settings;DesktopSettings;X-XFCE-SettingsDialog;X-XFCE-HardwareSettings;\n")
    write(os.path.join(apps, "terminal.desktop"), "[Desktop Entry]\nType=Application\nName=Xfce Terminal\n"
          "Exec=xfce4-terminal\nIcon=utilities-terminal\n")
    write(os.path.join(apps, "hidden.desktop"), "[Desktop Entry]\nType=Application\nName=Hidden Thing\n"
          "Exec=/usr/bin/true\nNoDisplay=true\n")
    write(os.path.join(apps, "otherdesktop.desktop"), "[Desktop Entry]\nType=Application\nName=Other Desktop Only Thing\n"
          "Exec=/usr/bin/true\nOnlyShowIn=GNOME;\n")
    # launchers whose program is gone (script deleted, package removed) and ones that only look like it
    write(os.path.join(apps, "gone-script.desktop"), "[Desktop Entry]\nType=Application\nName=Gone Gadget\n"
          "Exec=/usr/bin/python3 /nonexistent-w10s/gone_gadget.py\n")
    write(os.path.join(apps, "gone-program.desktop"), "[Desktop Entry]\nType=Application\nName=Gone Program\n"
          "Exec=no-such-program-w10s --flag %U\n")
    write(os.path.join(apps, "env-wrapped.desktop"), "[Desktop Entry]\nType=Application\nName=Wrapped Widget\n"
          "Exec=env FOO=1 /usr/bin/true --run\n")
    write(os.path.join(apps, "env-gone.desktop"), "[Desktop Entry]\nType=Application\nName=Wrapped Gone Widget\n"
          "Exec=env FOO=1 /nonexistent-w10s/widget\n")
    os.symlink(os.path.join(h, "Documents"), os.path.join(h, "Desktop", "DocsLink"))
    os.symlink(os.path.join(h, "Documents", "meeting-notes.md"), os.path.join(h, "Desktop", "notes-link.md"))
    os.mkfifo(os.path.join(h, "Documents", "a-pipe"))
    d1 = os.path.join(root, "drives", "usb1")
    write(os.path.join(d1, "Movies/Great Film (2019).mkv"), b"x")
    write(os.path.join(d1, "Windows/System32/notepad.exe"), b"MZ")
    write(os.path.join(d1, "Program Files/App/app.exe"), b"MZ")
    write(os.path.join(d1, "Users/bob/AppData/Local/thing.dat"), b"x")
    write(os.path.join(d1, "Users/bob/Documents/bob letter.txt"), "letter with wordbobletter")
    write(os.path.join(d1, "$RECYCLE.BIN/S-1-5/deleted.txt"), "x")
    write(os.path.join(d1, "System Volume Information/tracking.log"), "x")
    write(os.path.join(d1, "wallet.dat"), b"walletbytes")
    d2 = os.path.join(root, "drives", "usb2")
    write(os.path.join(d2, "usr/bin/tool"), b"x")
    write(os.path.join(d2, "etc/passwd"), "root:x")
    write(os.path.join(d2, "Games/Linux Game/data.pak"), b"x")
    write(os.path.join(d2, "photos/cat picture.jpg"), b"x")
    n = os.path.join(root, "net", "share")
    write(os.path.join(n, "Shared Docs/network report.txt"), "networdcontent")
    write(os.path.join(n, "Media/network film.mp4"), b"x")


def bulk(root, count, seed):
    """`count` files with plausible names spread over a few thousand folders."""
    rnd = random.Random(seed)
    words = WORDS + UA
    bases = [os.path.join(root, "home", "bulk"), os.path.join(root, "drives", "usb1", "bulk"),
             os.path.join(root, "drives", "usb2", "bulk"), os.path.join(root, "net", "share", "bulk")]
    shares = [0.55, 0.2, 0.15, 0.10]
    made = 0
    for base, share in zip(bases, shares):
        target = int(count * share)
        dirs = [base]
        os.makedirs(base, exist_ok=True)
        n = 0
        while n < target:
            parent = rnd.choice(dirs[-400:]) if rnd.random() < 0.7 else rnd.choice(dirs)
            if parent.count(os.sep) - base.count(os.sep) < 7 and rnd.random() < 0.6:
                d = os.path.join(parent, "%s %s" % (rnd.choice(words), rnd.choice(words)) if rnd.random() < 0.5
                                 else "%s_%d" % (rnd.choice(words), rnd.randrange(1900, 2030)))
                if not os.path.exists(d):
                    os.mkdir(d)
                    dirs.append(d)
                parent = d
            k = min(target - n, rnd.randrange(1, 60))
            for _ in range(k):
                style = rnd.random()
                ext = rnd.choice(EXTS)
                if style < 0.35:
                    stem = " ".join(rnd.choice(words) for _ in range(rnd.randrange(1, 4)))
                elif style < 0.6:
                    stem = "_".join(rnd.choice(words) for _ in range(rnd.randrange(1, 4))) + "_%d" % rnd.randrange(1, 999)
                elif style < 0.75:
                    stem = "IMG_%d%02d%02d_%06d" % (rnd.randrange(2008, 2026), rnd.randrange(1, 13), rnd.randrange(1, 29), rnd.randrange(1000000))
                elif style < 0.9:
                    stem = "".join(w.capitalize() for w in (rnd.choice(words) for _ in range(rnd.randrange(2, 4))))
                else:
                    stem = "%s-%s.v%d" % (rnd.choice(words), rnd.choice(words), rnd.randrange(1, 9))
                p = os.path.join(parent, stem + ("." + ext if ext else ""))
                if os.path.exists(p):
                    continue
                with open(p, "wb") as f:
                    if ext in TEXT_EXT and rnd.random() < 0.5:
                        f.write((" ".join(rnd.choice(words) for _ in range(rnd.randrange(5, 120)))).encode())
                n += 1
        made += n
    return made


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--files", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    root = os.path.abspath(a.dir)
    marker = os.path.join(root, ".nfua-search-sandbox")
    if os.path.exists(root) and os.listdir(root) and not os.path.exists(marker):
        sys.exit("refusing: %s exists and is not a Search sandbox" % root)
    os.makedirs(root, exist_ok=True)
    open(marker, "w").close()
    fixed(root)
    n = bulk(root, a.files, a.seed)
    print("sandbox %s: fixed files + %d bulk files" % (root, n))


if __name__ == "__main__":
    main()
