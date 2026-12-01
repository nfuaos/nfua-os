#!/usr/bin/env python3
"""fdcore without Qt or D-Bus: options, filters, choices, the File name box."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
import fdwire  # library path
fdwire.setup()
assert fdwire.LIB
from nfua_common.testing.check import Checks
import fdcore as C

t = Checks("nfua-filedialog core")
tmp = tempfile.mkdtemp(prefix="nfuafd-core-")
# a private MIME database: text/plain with a child type, two image types
mime = os.path.join(tmp, "mime"); os.makedirs(mime)
open(os.path.join(mime, "globs2"), "w").write(
    "# comment\n50:text/plain:*.txt\n50:text/x-python:*.py\n50:image/png:*.png\n50:image/jpeg:*.jpg\n50:image/jpeg:*.jpeg\n")
open(os.path.join(mime, "subclasses"), "w").write("text/x-python text/plain\n")
C.MIME_DIRS = [mime]

t.eq(C.path_of(b"/home/a b\0"), "/home/a b", "bytes path, NUL cut")
t.eq(C.path_of([47, 116, 0]), "/t", "list of ints path")
t.eq(C.path_of(None), "", "missing path")
t.eq(C.mnemonic("_Open"), "&Open", "mnemonic _ -> &")
t.eq(C.mnemonic("Save __as & go"), "Save _as && go", "__ and & kept as text")
t.eq(C.uri("/tmp/a b#c"), "file:///tmp/a%20b%23c", "uri quoting")
t.eq(C.path_from_uri("file:///tmp/a%20b"), "/tmp/a b", "uri back to path")

t.eq(C.mime_globs("text/plain"), ["*.txt", "*.py"], "MIME globs include sub-types")
t.eq(C.mime_globs("image/*"), ["*.jpg", "*.jpeg", "*.png"], "type/* family")
t.eq(C.mime_globs("application/octet-stream"), ["*"], "octet-stream = all")

f = C.Filter("Text", [(0, "*.txt"), (0, "*.TEXT")])
t.eq(f.label(), "Text (*.txt;*.TEXT)", "label shows patterns")
t.eq(C.Filter("Text files (*.txt)", [(0, "*.txt")]).label(), "Text files (*.txt)", "name with patterns kept")
t.ok(f.matches("A.TXT") and f.matches("b.text") and not f.matches("c.md"), "glob match ignores case")
t.ok(C.Filter("Img", [(1, "image/png")]).matches("x.png"), "MIME filter matches by glob")
t.eq(f.default_ext(), ".txt", "default extension")
t.eq(C.Filter("All", [(0, "*")]).default_ext(), "", "no extension for *")

opts = {"filters": [("Text", [(0, "*.txt")]), ("Images", [(1, "image/png")])],
        "current_filter": ("Images", [(1, "image/png")]),
        "choices": [("enc", "Encoding", [("u", "UTF-8"), ("l", "Latin-1")], "l"), ("ro", "Read-only", [], "true"),
                    ("bad",)],
        "accept_label": "_Pick", "multiple": True, "current_folder": b"/tmp\0"}
r = C.Request("open", "", opts, "org.app", "x11:1a")
t.eq((r.mode, r.title, r.multiple, r.filter_index, r.accept_label, r.current_folder),
     ("open", "Open", True, 1, "&Pick", "/tmp"), "open request decoded")
t.eq([(c.id, c.value, c.is_check) for c in r.choices], [("enc", "l", False), ("ro", "true", True)],
     "choices decoded, broken one dropped")
r2 = C.Request("open", "Choose", {"filters": opts["filters"], "current_filter": ("Other", [(0, "*.md")])})
t.eq((r2.filters[0].name, r2.filter_index), ("Other", 0), "current_filter outside the list is shown first")
r3 = C.Request("open", "", {"directory": True, "filters": opts["filters"]})
t.eq((r3.mode, r3.title, r3.filters, r3.accept_label), ("folder", "Select Folder", [], "Select Folder"), "directory -> Select Folder")
r4 = C.Request("save", "", {"current_file": b"/home/x/report.txt\0"})
t.eq((r4.mode, r4.current_folder, r4.current_name, r4.multiple), ("save", "/home/x", "report.txt", False), "save current_file")
r5 = C.Request("savefiles", "", {"files": [b"a.txt\0", b"b.txt\0"], "current_folder": b"/srv\0"})
t.eq((r5.mode, r5.files), ("savefiles", ["a.txt", "b.txt"]), "savefiles names")
ans = C.answer(["/tmp/x y"], r)
t.eq(ans, {"uris": ["file:///tmp/x%20y"], "choices": [("enc", "l"), ("ro", "true")],
           "current_filter": ("Images", [(1, "image/png")])}, "answer: uris, choices, current_filter")
t.eq(C.answer(["/a"], C.Request("open", "", {})), {"uris": ["file:///a"]}, "plain answer")

# File name box
d = os.path.join(tmp, "box"); os.makedirs(os.path.join(d, "sub"))
open(os.path.join(d, "a.txt"), "w").close(); open(os.path.join(d, "b c.txt"), "w").close()
txt = C.Filter("Text", [(0, "*.txt")])
t.eq(C.interpret("", d, "open"), ("none",), "empty box")
t.eq(C.interpret("*.py;*.txt", d, "open"), ("filter", ["*.py", "*.txt"]), "pattern = filter")
t.eq(C.interpret("sub", d, "open"), ("navigate", os.path.join(d, "sub")), "folder name navigates")
t.eq(C.interpret("~", d, "open"), ("navigate", os.path.expanduser("~")), "~ navigates home")
t.eq(C.interpret("a.txt", d, "open"), ("accept", [os.path.join(d, "a.txt")]), "open existing")
t.eq(C.interpret("nope.txt", d, "open")[0], "error", "open missing = error")
t.ok("File not found." in C.interpret("nope.txt", d, "open")[2], "classic wording: File not found")
t.eq(C.interpret('"a.txt" "b c.txt"', d, "open", multiple=True),
     ("accept", [os.path.join(d, "a.txt"), os.path.join(d, "b c.txt")]), "quoted names, multiple")
t.eq(C.interpret('"b c.txt"', d, "open"), ("accept", [os.path.join(d, "b c.txt")]), "one quoted name")
t.eq(C.interpret("/no/such/dir/x", d, "open")[0], "error", "missing folder = error")
t.ok("Path does not exist." in C.interpret("/no/such/dir/x", d, "save", txt)[2], "classic wording: Path does not exist")
t.eq(C.interpret("report", d, "save", txt), ("accept", [os.path.join(d, "report.txt")]), "save adds the type's extension")
t.eq(C.interpret("report.md", d, "save", txt), ("accept", [os.path.join(d, "report.md")]), "own extension kept")
t.eq(C.interpret("a", d, "save", txt), ("replace", os.path.join(d, "a.txt")), "existing -> replace question")
t.eq(C.interpret("file://" + d + "/new.txt", d, "save", txt), ("accept", [os.path.join(d, "new.txt")]), "file:// URL typed")
t.eq(C.interpret("sub", d, "folder"), ("accept", [os.path.join(d, "sub")]), "Select Folder accepts a typed folder")
t.eq(C.interpret("nope", d, "folder")[0], "error", "Select Folder: missing folder")
t.eq(C.change_ext("notes.txt", txt, C.Filter("Md", [(0, "*.md")])), "notes.md", "type change swaps extension")
t.eq(C.change_ext("notes", txt, C.Filter("Md", [(0, "*.md")])), "notes.md", "type change adds extension")
t.eq(C.change_ext("notes.tar.gz", txt, C.Filter("All", [(0, "*")])), "notes.tar.gz", "All files keeps the name")
t.eq(C.replace_text("/x/a.txt"), "a.txt already exists.\nDo you want to replace it?", "replace wording")
paths, exist = C.save_files_targets(d, ["a.txt", "../z.txt", "new.bin"])
t.eq((paths, exist), ([os.path.join(d, "a.txt"), os.path.join(d, "z.txt"), os.path.join(d, "new.bin")],
                      [os.path.join(d, "a.txt")]), "savefiles targets stay in the folder")
t.eq([C.access_key(x) for x in ("File &name:", "Fish && Chips", "&&a &Bc", "plain", "end&")], ["n", "", "b", "", ""],
     "B2: access key letter of a Qt label")
t.eq([C.drop_access_key(x) for x in ("&New", "R&&D &Save", "none")], ["New", "R&&D Save", "none"], "B2: access key dropped, real && kept")
t.eq(C.plain_text("Salt & Pepper"), "Salt && Pepper", "B2 X3: a caller's & shown as a real &")

# AUD-42: untrusted portal SaveFile current_name sanitization and allow_path gating
for raw, want in [
    ("../.config/autostart/x.desktop", "x.desktop"),
    ("~/.bashrc", ".bashrc"),
    ("/etc/passwd", "passwd"),
    ("a\\b\\c.txt", "c.txt"),
    (".", ""),
    ("..", ""),
    ("~", ""),
    ("~root", ""),
]:
    req_s = C.Request("save", "", {"current_name": raw})
    t.eq(req_s.current_name, want, "AUD-42 sanitize Request current_name: %r" % raw)
    t.eq(C.sanitize_name(raw), want, "AUD-42 sanitize_name: %r" % raw)
t.eq(C.Request("save", "", {"current_file": b"../.config/autostart/x.desktop\0"}).current_name, "x.desktop",
     "AUD-42 sanitize Request current_file basename")
t.eq(C.resolve("../.config/autostart/x.desktop", d, allow_path=False), os.path.join(d, "x.desktop"),
     "AUD-42 resolve allow_path=False strips .. traversal")
t.eq(C.resolve("~/.bashrc", d, allow_path=False), os.path.join(d, ".bashrc"),
     "AUD-42 resolve allow_path=False strips ~/ home escape")
t.eq(C.resolve("/etc/passwd", d, allow_path=False), os.path.join(d, "passwd"),
     "AUD-42 resolve allow_path=False strips leading /etc/")
t.eq(C.resolve("a\\b\\c.txt", d, allow_path=False), os.path.join(d, "c.txt"),
     "AUD-42 resolve allow_path=False strips backslashes")
t.eq(C.resolve("../escape.txt", d, allow_path=True), os.path.normpath(os.path.join(d, "../escape.txt")),
     "AUD-42 resolve allow_path=True honors .. when user edited")
t.eq(C.resolve("~/.bashrc", d, allow_path=True), os.path.expanduser("~/.bashrc"),
     "AUD-42 resolve allow_path=True honors ~ when user edited")

# Adversarial review regressions: SaveFiles traversal, malicious filter glob, bidi/control stripping
r6 = C.Request("savefiles", "", {"files": [b"..\0", b"a/..\0", b".\0", b"a\\b\\c.txt\0", "ok.txt"]})
t.eq(r6.files, ["untitled", "untitled", "untitled", "c.txt", "ok.txt"],
     "P0-08: SaveFiles Request sanitizes names and keeps positional slots for . / ..")
paths2, exist2 = C.save_files_targets(d, [b"..\0", b"a/..\0", b".\0", b"a\\b\\c.txt\0", "a.txt"])
t.eq((paths2, exist2),
     ([os.path.join(d, "untitled"), os.path.join(d, "untitled (2)"), os.path.join(d, "untitled (3)"),
       os.path.join(d, "c.txt"), os.path.join(d, "a.txt")], [os.path.join(d, "a.txt")]),
     "P0-08: save_files_targets prevents folder escape, preserves length, and deduplicates")
dup_paths, dup_exist = C.save_files_targets(d, [b"a/index.html\0", b"b/index.html\0", b"c/index.html\0", "index (2).html"])
t.eq(dup_paths,
     [os.path.join(d, "index.html"), os.path.join(d, "index (2).html"),
      os.path.join(d, "index (3).html"), os.path.join(d, "index (2) (2).html")],
     "P0-08: intra-batch duplicate basenames deduplicated cleanly")

# P1-01: surrogateescape non-UTF-8 filenames
raw_p = os.fsdecode(b"/tmp/test\xff\xfe.txt")
t.eq(C.uri(raw_p), "file:///tmp/test%FF%FE.txt", "P1-01: uri encodes raw non-UTF-8 bytes")
t.eq(C.path_from_uri("file:///tmp/test%FF%FE.txt"), raw_p, "P1-01: path_from_uri decodes raw bytes")
t.eq(C.answer([raw_p], C.Request("open", "", {})), {"uris": ["file:///tmp/test%FF%FE.txt"]},
     "P1-01: answer handles surrogateescape path")
t.eq(C.resolve("file:///tmp/test%FF%FE.txt", d, allow_path=True), raw_p, "P1-01: resolve preserves raw bytes")

# P1-02: multi-file quoting with " and \, unwritable Save folder, Request.writable
q1, q2 = 'say "hi".txt', "a\\b.txt"
open(os.path.join(d, q1), "w").close()
open(os.path.join(d, q2), "w").close()
formatted = C.format_names([q1, q2])
t.eq(C.split_names(formatted), [q1, q2], "P1-02: format_names/split_names round-trip quotes and backslashes")
t.eq(C.interpret(formatted, d, "open", multiple=True),
     ("accept", [os.path.join(d, q1), os.path.join(d, q2)]), "P1-02: interpret multi-file with quotes/backslash")
t.eq(C.interpret(C.format_names([q1]), d, "open", multiple=False),
     ("accept", [os.path.join(d, q1)]), "P1-02: interpret single quoted name with inner quotes")

ro_dir = os.path.join(tmp, "ro_dir")
os.makedirs(ro_dir)
open(os.path.join(ro_dir, "locked.txt"), "w").close()
os.chmod(ro_dir, 0o555)
try:
    err_new = C.interpret("out.txt", ro_dir, "save", txt)
    err_exist = C.interpret("locked.txt", ro_dir, "save", txt)
    t.ok(err_new[0] == "error" and "can't save here" in err_new[2], "P1-02: Save rejects unwritable folder")
    t.ok(err_exist[0] == "error" and "can't save here" in err_exist[2], "P1-02: Save rejects replace in unwritable folder")
finally:
    os.chmod(ro_dir, 0o755)
t.eq(C.Request("open", "", {"writable": True}).writable, True, "P1-02: Request decodes writable=True")
t.eq(C.Request("open", "", {}).writable, False, "P1-02: Request writable defaults to False")

bad_flt = C.Filter("Evil", [(0, "*.txt/../../evil")])
t.eq(bad_flt.default_ext(), "", "Filter.default_ext rejects slash traversal")
t.ok(not bad_flt.has_ext("report.txt/../../evil"), "Filter.has_ext rejects slash traversal")
t.eq(C.interpret("report", d, "save", bad_flt, allow_path=True), ("accept", [os.path.join(d, "report")]),
     "Save with name_edited=True cannot traverse via malicious filter ext")
t.eq(C.change_ext("notes.txt", txt, bad_flt), "notes.txt", "change_ext refuses malicious filter ext")
for pat in ("*.txt\\..\\evil", "*.txt\0evil"):
    f_bad = C.Filter("Bad", [(0, pat)])
    t.eq(f_bad.default_ext(), "", "Filter.default_ext rejects %r" % pat)
    t.ok(not f_bad.has_ext("report" + pat[1:]), "Filter.has_ext rejects %r" % pat)

for raw, want in [
    ("ev\nil\x7f\x01\x1f_\u202e\u202a\u2066name\u2069.txt", "evil_name.txt"),
    ("\u202e..", ""),
    ("..\x01", ""),
    ("a/\x1f..", ""),
    ("\x01\x7f\u202c\u2067", ""),
]:
    t.eq(C.sanitize_name(raw), want, "sanitize_name strips control and bidi chars: %r" % raw)

import shutil; shutil.rmtree(tmp)
sys.exit(t.finish())
