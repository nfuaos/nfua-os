#!/usr/bin/python3
"""--copyright / --brand-check --release licence part, on a throwaway git repo in a temp folder."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import licences  # noqa: E402

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok    " + name)
    else:
        failed += 1
        print("FAIL  %s  %s" % (name, detail))


MIT = "MIT License\n\nCopyright (c) Example Corp. All rights reserved.\n\nPermission is hereby granted, free of charge, to any person\n"
GPL = "                    GNU GENERAL PUBLIC LICENSE\n                       Version 3, 29 June 2007\n"
OFL = "Copyright 2010 Some Foundry\n\nThis Font Software is licensed under the SIL Open Font License, Version 1.1.\nSIL OPEN FONT LICENSE Version 1.1\n"


def make(repo, files):
    for rel, text in files.items():
        p = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb" if isinstance(text, bytes) else "w") as f:
            f.write(text)
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
    subprocess.run(["git", "init", "-q", repo], check=True, env=env)
    subprocess.run(["git", "-C", repo, "add", "-A"], check=True, env=env)


check("detect MIT", licences.detect(MIT) == "MIT")
check("detect GPL-3.0", licences.detect(GPL) == "GPL-3.0")
check("detect OFL", licences.detect(OFL) == "OFL-1.1")
check("detect Unlicense", licences.detect(licences.UNLICENSE_TEXT) == "Unlicense")
check("detect SOURCE.txt line", licences.detect("Licence:   MIT (LICENSE in this folder)") == "MIT")
check("nothing known", licences.detect("all rights reserved") is None)
check("notice of MIT", licences.notice_of(MIT) == "Example Corp. All rights reserved.", licences.notice_of(MIT))

with tempfile.TemporaryDirectory(prefix="w10s-licences-") as tmp:
    repo = os.path.join(tmp, "nfua-demo")
    slots = {"format": 1, "app": "demo", "root": "..", "slots": [
        {"id": "demo.app", "where": "x", "sizes": [16], "current": "pics/app.png", "origin": "ours",
         "source": "Demo Set/app", "fallback": None, "tint": False}]}
    make(repo, {
        "LICENSE": licences.UNLICENSE_TEXT, "demo.py": "print(1)\n", "README.md": "# demo\n",
        "assets/slots.json": json.dumps(slots), "assets/logo/nfua.svg": "<svg/>", "pics/app.png": b"\x89PNG",
        "vendor/fluent/LICENSE": MIT, "vendor/fluent/font.ttf": b"\0", "vendor/fluent/map.json": "{}",
        "fonts/Some.ttf": b"\0", "tests/fixtures/shot.png": b"\x89PNG", "third_party/lib/x.py": "x=1\n",
        "gpl/COPYING": GPL, "gpl/tool.c": "int x;\n",
        "fonts2/selawik/OFL.txt": OFL, "fonts2/selawik/selawk.ttf": b"\0", "fonts2/selawik/FONTLOG.txt": "log\n",
    })
    res = licences.classify(repo)
    check("code = the rest", sorted(res["code"]) == ["LICENSE", "README.md", "assets/slots.json", "demo.py"], res["code"])
    check("art = assets/ + slots.json current", sorted(res["art"]) == ["assets/logo/nfua.svg", "pics/app.png"], res["art"])
    check("third-party folders found with their own licence", {k: v["spdx"] for k, v in res["third"].items()} ==
          {"vendor/fluent": "MIT", "gpl": "GPL-3.0", "fonts2/selawik": "OFL-1.1"}, {k: v["spdx"] for k, v in res["third"].items()})
    check("a font beside OFL.txt is OFL, with its notice", "fonts2/selawik/selawk.ttf" in res["third"]["fonts2/selawik"]["members"]
          and res["third"]["fonts2/selawik"]["copyright"] == "2010 Some Foundry", res["third"]["fonts2/selawik"])
    check("the vendored font is not relabelled", "vendor/fluent/font.ttf" in res["third"]["vendor/fluent"]["members"])
    unk = sorted(f for f, _w in res["unknown"])
    check("unknown: loose font, fixture picture, vendored code without licence",
          unk == ["fonts/Some.ttf", "tests/fixtures/shot.png", "third_party/lib/x.py"], unk)
    check("root licence = Unlicense", res["root_licence"] == "Unlicense", res["root_licence"])
    probs = licences.release_problems(res)
    check("release fails on the 3 unknown files", len(probs) == 3, probs)

    text = licences.dep5("nfua-demo", res, roots=[tmp])
    check("DEP-5 header", text.startswith("Format: " + licences.DEP5))
    check("code stanza: Unlicense, the holder's line", "Files: *\nCopyright: %s\nLicense: Unlicense" % licences.COPYRIGHT in text)
    check("art stanza: CC0-1.0", "\nCopyright: %s\nLicense: CC0-1.0" % licences.COPYRIGHT in text and "assets/logo/nfua.svg" in text)
    check("third party keeps its notice", "Files: vendor/fluent/*\nCopyright: Example Corp. All rights reserved.\nLicense: MIT" in text)
    check("GPL folder kept as GPL-3.0", "Files: gpl/*" in text and "License: GPL-3.0" in text)
    check("no placeholder left", "TODO" not in text and "PLACEHOLDER" not in text.upper())
    check("unknown files get no stanza", "fonts/Some.ttf" not in text)
    check("provenance missing is said", "Demo Set: PROVENANCE.md not found" in text)
    os.makedirs(os.path.join(tmp, "Demo Set"))
    open(os.path.join(tmp, "Demo Set", "PROVENANCE.md"), "w").close()
    check("provenance found", "Demo Set: PROVENANCE.md of the set" in licences.dep5("nfua-demo", res, roots=[tmp]))
    check("license paragraphs for every id used", all(("\nLicense: %s\n" % s) in text for s in ("CC0-1.0", "GPL-3.0", "MIT", "Unlicense")))

    clean = os.path.join(tmp, "clean")
    make(clean, {"x.py": "1\n"})
    p = licences.release_problems(licences.classify(clean))
    check("no root LICENSE fails the release", any("no LICENSE file" in x for x in p), p)

    # AUD-55: ELF / PE binary magic detection (with vs without a third-party folder licence)
    binrepo = os.path.join(tmp, "nfua-bins")
    make(binrepo, {
        "LICENSE": licences.UNLICENSE_TEXT,
        "app.py": "#!/usr/bin/python3\nprint('ok')\n",
        "helper.sh": "#!/bin/sh\necho ok\n",
        "assets/beep.wav": b"RIFF\x00\x00\x00\x00WAVE",
        "assets/pic.jpg": b"\xff\xd8\xff\xe0",
        "assets/pic.png": b"\x89PNG\r\n\x1a\n",
        "bin/native": b"\x7fELF\x02\x01\x01\x00",
        "tools/win.exe": b"MZ\x90\x00\x03\x00",
        "third/mitbin/LICENSE": MIT,
        "third/mitbin/native": b"\x7fELF\x02\x01\x01\x00",
        "third/mitbin/win.exe": b"MZ\x90\x00",
        "third/mitbin/font.ttf": b"\x00\x01\x00\x00",
    })
    bres = licences.classify(binrepo)
    check("non-binaries (.py, .sh, .wav) stay in code, NFUA pictures stay in art",
          sorted(bres["code"]) == ["LICENSE", "app.py", "assets/beep.wav", "helper.sh"]
          and sorted(bres["art"]) == ["assets/pic.jpg", "assets/pic.png"],
          (bres["code"], bres["art"]))
    bunk = dict(bres["unknown"])
    check("unlicensed ELF and MZ binaries are unknown with prebuilt-binary reason",
          set(bunk) == {"bin/native", "tools/win.exe"}
          and all(v == "a prebuilt binary without a licence file next to it" for v in bunk.values()),
          bres["unknown"])
    check("licensed ELF/MZ/TTF inside third/mitbin are attributed to MIT, not unknown",
          "third/mitbin" in bres["third"] and bres["third"]["third/mitbin"]["spdx"] == "MIT"
          and {"third/mitbin/native", "third/mitbin/win.exe", "third/mitbin/font.ttf"} <= set(bres["third"]["third/mitbin"]["members"]),
          bres["third"])
    bprobs = licences.release_problems(bres)
    check("release_problems flags the 2 unlicensed binaries only", len(bprobs) == 2, bprobs)
    btext = licences.dep5("nfua-bins", bres, roots=[tmp])
    check("unlicensed binaries get no DEP-5 stanza; licensed third-party binaries are covered",
          "bin/native" not in btext and "tools/win.exe" not in btext and "Files: third/mitbin/*" in btext, btext)

    # the command itself: dry print and --write, only inside the temp folder
    env = dict(os.environ, WIN10SHELL_TEST_APPS=repo)
    out = os.path.join(tmp, "out", "debian", "copyright")
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import nfua_shell as w, licences as l\n"
                        "res = l.classify(%r)\nopen(%r, 'w').close() if False else None\nprint(len(res['code']))" % (HERE, repo, out)],
                       capture_output=True, text=True)
    check("module imports beside win10shell", r.returncode == 0 and r.stdout.strip() == "4", r.stderr[-300:])
    # --copyright on the throwaway repo through cmd_copyright itself (no --tree: in an official
    # --tree / --committed run this folder is a snapshot copy, not a git worktree)
    import contextlib
    import io
    import nfua_shell as win10shell

    class A:
        names, tree, write = ["demo"], None, out
    demo = [{"id": "demo", "dir": "nfua-demo", "path": repo}]

    def run_copyright():
        buf, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
                rc = win10shell.cmd_copyright(demo, A)
        except SystemExit as e:
            rc = e.code
        return rc, buf.getvalue(), err.getvalue()
    os.makedirs(os.path.dirname(out))
    open(out, "w").write("something else\n")
    rc, so, se = run_copyright()
    check("--write leaves a non-DEP-5 file alone", isinstance(rc, str) and "not a DEP-5" in rc
          and open(out).read() == "something else\n", (rc, so[-200:], se[-200:]))
    os.remove(out)
    rc, so, se = run_copyright()
    check("--write writes a DEP-5 file (exit 1: the repo has unknown files)", rc == 1 and os.path.exists(out)
          and open(out).read().startswith("Format: ") and "wrote " in so and "UNKNOWN licence: fonts/Some.ttf" in se,
          (rc, so[-200:], se[-300:]))
    rc, so, se = run_copyright()
    check("--write replaces its own DEP-5 file", rc == 1 and open(out).read().startswith("Format: "), (rc, so[-200:]))
    A.write = None
    rc, so, se = run_copyright()
    check("dry print by default", rc == 1 and so.startswith("Format: ") and "License: CC0-1.0" in so, (rc, so[:200]))

    # ---- GPL-2.0-or-later root licence (COPYING + root_copyright)
    GPL2 = "                    GNU GENERAL PUBLIC LICENSE\n                       Version 2, June 1991\n"
    gpl_repo = os.path.join(tmp, "gpl2-app")
    make(gpl_repo, {"COPYING": GPL2, "src/main.c": "int main(void){return 0;}\n",
                    "packaging/copyright": "Format: %s\nUpstream-Name: gpl2-app\n\nFiles: *\nCopyright: 2021 First Author\nLicense: GPL-2.0-or-later\n" % licences.DEP5})
    gres = licences.classify(gpl_repo)
    check("packaging/copyright is not treated as a third-party licence folder", not gres["third"], gres["third"])
    check("COPYING GPL-2.0 detected as root_licence", gres["root_licence"] == "GPL-2.0", gres["root_licence"])
    check("release_problems defaults to Unlicense and flags GPL-2.0",
          len(licences.release_problems(gres)) == 1 and "GPL-2.0" in licences.release_problems(gres)[0],
          licences.release_problems(gres))
    check("release_problems with expected_root=GPL-2.0-or-later accepts GPL-2.0 COPYING",
          licences.release_problems(gres, expected_root="GPL-2.0-or-later") == [],
          licences.release_problems(gres, expected_root="GPL-2.0-or-later"))
    check("release_problems with expected_root=GPL-2.0-or-later rejects missing root file",
          len(licences.release_problems({"unknown": [], "root_licence": None}, expected_root="GPL-2.0-or-later")) == 1)
    check("release_problems with expected_root=GPL-2.0-or-later rejects MIT root file",
          len(licences.release_problems({"unknown": [], "root_licence": "MIT"}, expected_root="GPL-2.0-or-later")) == 1)
    gtext = licences.dep5("gpl2-app", gres, root_licence="GPL-2.0-or-later",
                          root_copyright="2021 First Author; 2026 Second Author")
    check("GPL-2.0-or-later DEP-5 uses GPL-2.0-or-later on Files: * and splits copyright holders",
          "Files: *\nCopyright: 2021 First Author\n           2026 Second Author\nLicense: GPL-2.0-or-later\n" in gtext,
          gtext)
    check("GPL-2.0-or-later DEP-5 omits Unlicense and emits GPL-2.0-or-later paragraph",
          "Unlicense" not in gtext
          and "\nLicense: GPL-2.0-or-later\n" in gtext
          and "/usr/share/common-licenses/GPL-2" in gtext,
          gtext)
    gtext_compat = licences.dep5("gpl2-app", gres)
    check("dep5 without root_licence stays backward-compatible (Unlicense)",
          "Files: *\nCopyright: %s\nLicense: Unlicense" % licences.COPYRIGHT in gtext_compat, gtext_compat)
    # cmd_copyright passes app root_licence and copyright through
    gapp = [{"id": "gpl2", "dir": "gpl2-app", "path": gpl_repo,
             "root_licence": "GPL-2.0-or-later", "copyright": "2021 First Author; 2026 Second Author"}]
    buf, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        rc = win10shell.cmd_copyright(gapp, type("B", (), {"names": ["gpl2"], "tree": None, "write": None})())
    check("cmd_copyright uses app root_licence & copyright",
          rc == 0 and "License: GPL-2.0-or-later" in buf.getvalue() and "2021 First Author" in buf.getvalue(),
          (rc, buf.getvalue()[:300]))

    # ---- fluent: slots -> MIT stanza in DEP-5
    no_fluent_repo = os.path.join(tmp, "no-fluent")
    make(no_fluent_repo, {
        "LICENSE": licences.UNLICENSE_TEXT,
        "assets/slots.json": json.dumps({"format": 1, "app": "x", "root": ".", "slots": [
            {"id": "x.a", "where": "x", "sizes": [16], "current": "glyph:x", "origin": "ours", "fallback": None}]}),
    })
    check("fluent_used is False when no slot uses fluent:",
          licences.classify(no_fluent_repo)["fluent_used"] is False)

    fluent_fb_repo = os.path.join(tmp, "fluent-fb")
    make(fluent_fb_repo, {
        "LICENSE": licences.UNLICENSE_TEXT,
        "run.py": "print(1)\n",
        "assets/slots.json": json.dumps({"format": 1, "app": "x", "root": ".", "slots": [
            {"id": "x.a", "where": "x", "sizes": [16], "current": None, "origin": "free", "fallback": "fluent:broom"}]}),
    })
    fres = licences.classify(fluent_fb_repo)
    check("fluent_used is True when fallback starts with fluent:", fres["fluent_used"] is True, fres)

    fluent_cur_repo = os.path.join(tmp, "fluent-cur")
    make(fluent_cur_repo, {
        "LICENSE": licences.UNLICENSE_TEXT,
        "assets/slots.json": json.dumps({"format": 1, "app": "x", "root": ".", "slots": [
            {"id": "x.a", "where": "x", "sizes": [16], "current": "fluent:home", "origin": "free", "fallback": None}]}),
    })
    check("fluent_used is True when current starts with fluent:",
          licences.classify(fluent_cur_repo)["fluent_used"] is True)

    fake_fluent = os.path.join(tmp, "fake-fluent")
    os.makedirs(fake_fluent)
    with open(os.path.join(fake_fluent, "LICENSE"), "w") as f:
        f.write(MIT)
    with open(os.path.join(fake_fluent, "SOURCE.txt"), "w") as f:
        f.write("Fluent System Icons fallback.\nLicence: MIT\n")
    ftext = licences.dep5("fluent-fb", fres, fluent_dir=fake_fluent)
    check("fluent DEP-5 adds MIT stanza with parsed holder, python3-nfua-common note, and MIT text",
          "Copyright: Example Corp. All rights reserved.\nLicense: MIT\n" in ftext
          and "python3-nfua-common" in ftext
          and "\nLicense: MIT\n" in ftext
          and "Permission is hereby granted, free of charge" in ftext,
          ftext)

    real_fluent = os.path.join(os.path.dirname(HERE), "nfua-common", "nfua_common", "data", "fluent")
    if os.path.isfile(os.path.join(real_fluent, "LICENSE")):
        rftext = licences.dep5("fluent-fb", fres, fluent_dir=real_fluent)
        real_holder = licences.notice_of(open(os.path.join(real_fluent, "LICENSE")).read())
        check("fluent DEP-5 reads real nfua-common fluent LICENSE dynamically",
              bool(real_holder)
              and ("Copyright: %s\nLicense: MIT\n" % real_holder) in rftext
              and "\nLicense: MIT\n" in rftext
              and "THE SOFTWARE IS PROVIDED" in rftext,
              rftext)

print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
