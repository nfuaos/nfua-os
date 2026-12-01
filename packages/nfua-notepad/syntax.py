"""Syntax highlighting for Super User Mode.

A line tokenizer per language: ``tokenize(line, state) -> (spans, state)`` with spans
``(start, end, kind)`` in code points and ``state`` a small hashable value carried to the next line
(open block comment, triple-quoted string, fenced code block…).  ``Highlighter`` keeps state
checkpoints every CHECK lines so painting any visible line only tokenizes from the nearest
checkpoint; edits drop the checkpoints after the first changed line (Buffer.dirty_from).
Far jumps in huge files start at most SYNC lines back in the default state, like most editors.
"""

import os
import re

CHECK = 64
SYNC = 1500
MAX_LINE = 20000          # longer lines are shown without colours

# --------------------------------------------------------------------------------------------
# Colours (VS-style light / Dark+)
# --------------------------------------------------------------------------------------------

LIGHT = dict(keyword="#0000ff", control="#af00db", type="#267f99", builtin="#795e26", function="#795e26",
             string="#a31515", number="#098658", comment="#008000", preproc="#af00db", decorator="#795e26",
             tag="#800000", attr="#e50000", key="#0451a5", section="#0000ff", heading="#0000ff",
             emphasis="#800080", link="#0070c1", code="#a31515", added="#098658", removed="#a31515",
             hunk="#af00db", header="#0000ff", error="#e51400", warning="#bf8803", info="#1a85ff",
             debug="#7f7f7f", timestamp="#098658", variable="#001080", constant="#0070c1", escape="#ee0000",
             punct="#000000", selector="#800000", property="#e50000", regex="#811f3f")
DARK = dict(keyword="#569cd6", control="#c586c0", type="#4ec9b0", builtin="#dcdcaa", function="#dcdcaa",
            string="#ce9178", number="#b5cea8", comment="#6a9955", preproc="#c586c0", decorator="#dcdcaa",
            tag="#569cd6", attr="#9cdcfe", key="#9cdcfe", section="#569cd6", heading="#569cd6",
            emphasis="#c586c0", link="#4fc1ff", code="#ce9178", added="#b5cea8", removed="#f44747",
            hunk="#c586c0", header="#569cd6", error="#f44747", warning="#cca700", info="#3794ff",
            debug="#8b8b8b", timestamp="#b5cea8", variable="#9cdcfe", constant="#4fc1ff", escape="#d7ba7d",
            punct="#d4d4d4", selector="#d7ba7d", property="#9cdcfe", regex="#d16969")

# --------------------------------------------------------------------------------------------
# Generic C-like / script tokenizer
# --------------------------------------------------------------------------------------------


def _words(s):
    return frozenset(s.split())


class Lang:
    name = "Plain Text"
    ext = ()
    names = ()            # exact file names (Makefile, Dockerfile…)

    def tokenize(self, s, state):
        return [], None


class Generic(Lang):
    def __init__(self, name, ext=(), names=(), keywords="", control="", types="", builtins="", constants="",
                 line=("//",), block=("/*", "*/"), strings=('"', "'"), triple=False, preproc=False,
                 decorator=False, variables=False, case_insensitive=False, backtick=False, raw_prefixes="",
                 nested_block=False):
        self.name, self.ext, self.names = name, tuple(ext), tuple(names)
        ci = case_insensitive
        norm = (lambda w: w.lower()) if ci else (lambda w: w)
        self.norm = norm
        self.kw = frozenset(norm(w) for w in keywords.split())
        self.control = frozenset(norm(w) for w in control.split())
        self.types = frozenset(norm(w) for w in types.split())
        self.builtins = frozenset(norm(w) for w in builtins.split())
        self.constants = frozenset(norm(w) for w in constants.split())
        self.block = block
        self.triple = triple
        self.backtick = backtick
        parts = []
        if block:
            parts.append(r"(?P<bopen>%s)" % re.escape(block[0]))
        for lc in line:
            parts.append(r"(?P<lcomment%d>%s.*)" % (len(parts), re.escape(lc) if lc != "#!" else "#"))
        if triple:
            parts.append(r"(?P<topen>[%s]?(?:\"\"\"|'''))" % re.escape(raw_prefixes) if raw_prefixes
                         else r"(?P<topen>\"\"\"|''')")
        for q in strings:
            pre = r"[%s]{0,2}" % re.escape(raw_prefixes) if raw_prefixes else ""
            parts.append(r"(?P<str%d>%s%s(?:\\.|[^%s\\])*(?:%s|$))" % (len(parts), pre, re.escape(q), re.escape(q), re.escape(q)))
        if backtick:
            parts.append(r"(?P<bopen_tick>`)")
        if preproc:
            parts.append(r"(?P<preproc>^\s*#\s*\w+)")
        if decorator:
            parts.append(r"(?P<decorator>@[\w.]+)")
        if variables:
            parts.append(r"(?P<variable>\$(?:\{[^}]*\}|\w+|[@*#?$!0-9-]))")
        parts.append(r"(?P<number>\b(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|\d[\d_]*\.?\d*(?:[eE][+-]?\d+)?)[a-zA-Z]{0,3}\b)")
        parts.append(r"(?P<word>[^\W\d]\w*)")
        parts.append(r"(?P<punct>[{}()\[\]])")
        self.rx = re.compile("|".join(parts), re.IGNORECASE if ci else 0)

    def tokenize(self, s, state):
        spans = []
        i = 0
        n = len(s)
        if state:
            end_tok, kind = state
            j = s.find(end_tok)
            while kind == "string" and j > 0 and s[j - 1] == "\\" and end_tok == "`":
                j = s.find(end_tok, j + 1)
            if j < 0:
                return [(0, n, kind)], state
            i = j + len(end_tok)
            spans.append((0, i, kind))
            state = None
        rx = self.rx
        after_class = False
        while i < n:
            m = rx.search(s, i)
            if m is None:
                break
            g = m.lastgroup
            a, b = m.span()
            if g == "bopen":
                j = s.find(self.block[1], b)
                if j < 0:
                    spans.append((a, n, "comment"))
                    return spans, (self.block[1], "comment")
                spans.append((a, j + len(self.block[1]), "comment"))
                i = j + len(self.block[1])
                continue
            if g == "topen":
                q = s[b - 3:b]
                j = s.find(q, b)
                if j < 0:
                    spans.append((a, n, "string"))
                    return spans, (q, "string")
                spans.append((a, j + 3, "string"))
                i = j + 3
                continue
            if g == "bopen_tick":
                j = b
                while True:
                    j = s.find("`", j)
                    if j < 0 or s[j - 1] != "\\":
                        break
                    j += 1
                if j < 0:
                    spans.append((a, n, "string"))
                    return spans, ("`", "string")
                spans.append((a, j + 1, "string"))
                i = j + 1
                continue
            if g.startswith("lcomment"):
                spans.append((a, n, "comment"))
                break
            if g.startswith("str"):
                spans.append((a, b, "string"))
            elif g == "word":
                w = self.norm(m.group())
                if after_class and w not in self.kw:
                    spans.append((a, b, "type"))
                    after_class = False
                    i = b
                    continue
                after_class = w in ("class", "struct", "interface", "enum", "trait", "record", "union", "impl")
                if w in self.kw:
                    spans.append((a, b, "keyword"))
                elif w in self.control:
                    spans.append((a, b, "control"))
                elif w in self.types:
                    spans.append((a, b, "type"))
                elif w in self.constants:
                    spans.append((a, b, "constant"))
                elif w in self.builtins:
                    spans.append((a, b, "builtin"))
                else:
                    k = b
                    while k < n and s[k] == " ":
                        k += 1
                    if k < n and s[k] == "(":
                        spans.append((a, b, "function"))
                    elif m.group()[:1].isupper() and len(m.group()) > 1 and not m.group().isupper():
                        spans.append((a, b, "type"))
            elif g != "punct":
                spans.append((a, b, g))
            i = b if b > a else a + 1
        return spans, state


# --------------------------------------------------------------------------------------------
# Special formats
# --------------------------------------------------------------------------------------------

class Markup(Lang):
    """XML / HTML / SVG."""
    name = "XML / HTML"
    ext = ("xml", "html", "htm", "xhtml", "svg", "xsd", "xsl", "xslt", "ui", "qrc", "kcfg", "plist", "csproj",
           "vcxproj", "props", "targets", "resx", "xaml", "rss", "atom", "desktop.xml", "mxml", "gpx", "kml")
    RX = re.compile(r"(?P<comment><!--)|(?P<cdata><!\[CDATA\[)|(?P<tag></?[\w:.-]+|<\?[\w:-]+|<![A-Za-z]+)"
                    r"|(?P<tagend>/?>|\?>)|(?P<entity>&[#\w]+;)")
    ATTR = re.compile(r"\s*(?:(?P<attr>[\w:.-]+)(?:\s*=\s*(?P<val>\"[^\"]*(?:\"|$)|'[^']*(?:'|$)|[^\s>]+))?|(?P<end>/?>|\?>))")

    def tokenize(self, s, state):
        spans = []
        i, n = 0, len(s)
        if state == "comment" or state == "cdata":
            end = "-->" if state == "comment" else "]]>"
            j = s.find(end)
            if j < 0:
                return [(0, n, "comment" if state == "comment" else "string")], state
            spans.append((0, j + 3, "comment" if state == "comment" else "string"))
            i = j + 3
            state = None
        if state == "tag":
            i = self._attrs(s, i, spans)
            if i is None:
                return spans, "tag"
            state = None
        while i < n:
            m = self.RX.search(s, i)
            if m is None:
                break
            a, b = m.span()
            g = m.lastgroup
            if g in ("comment", "cdata"):
                end = "-->" if g == "comment" else "]]>"
                j = s.find(end, b)
                kind = "comment" if g == "comment" else "string"
                if j < 0:
                    spans.append((a, n, kind))
                    return spans, g
                spans.append((a, j + 3, kind))
                i = j + 3
                continue
            if g == "tag":
                spans.append((a, b, "tag"))
                i = self._attrs(s, b, spans)
                if i is None:
                    return spans, "tag"
                continue
            spans.append((a, b, "tag" if g == "tagend" else "constant"))
            i = b
        return spans, None

    def _attrs(self, s, i, spans):
        n = len(s)
        while i < n:
            m = self.ATTR.match(s, i)
            if m is None or m.end() == i:
                j = s.find(">", i)
                if j < 0:
                    return None
                i = j
                continue
            if m.group("end"):
                spans.append((m.start("end"), m.end("end"), "tag"))
                return m.end()
            if m.group("attr"):
                spans.append((m.start("attr"), m.end("attr"), "attr"))
            if m.group("val"):
                spans.append((m.start("val"), m.end("val"), "string"))
            i = m.end()
        return None


class Json(Lang):
    name = "JSON"
    ext = ("json", "jsonc", "json5", "geojson", "webmanifest", "babelrc", "eslintrc", "har", "ipynb")
    RX = re.compile(r'(?P<string>"(?:\\.|[^"\\])*(?:"|$))|(?P<number>-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)'
                    r'|(?P<constant>\b(?:true|false|null)\b)|(?P<comment>//.*)|(?P<punct>[{}\[\]])')

    def tokenize(self, s, state):
        spans = []
        for m in self.RX.finditer(s):
            g = m.lastgroup
            a, b = m.span()
            if g == "string":
                k = b
                while k < len(s) and s[k] in " \t":
                    k += 1
                spans.append((a, b, "key" if k < len(s) and s[k] == ":" else "string"))
            elif g != "punct":
                spans.append((a, b, g))
        return spans, None


class Ini(Lang):
    name = "INI / Config"
    ext = ("ini", "cfg", "conf", "toml", "properties", "desktop", "service", "timer", "socket", "mount", "target",
           "path", "inf", "reg", "editorconfig", "gitconfig", "npmrc", "env", "rc", "theme")
    names = ("xfce4-session.rc", "helpers.rc", "mimeapps.list", ".gitconfig", ".env")
    SEC = re.compile(r"^\s*\[.*\]\s*$")
    KEY = re.compile(r"^(\s*)([^=:#;\s][^=:]*?)(\s*[=:])")
    VAL = re.compile(r'(?P<string>"(?:\\.|[^"\\])*"?|\'[^\']*\'?)|(?P<number>\b-?\d+(?:\.\d+)?\b)'
                     r'|(?P<constant>\b(?:true|false|yes|no|on|off|none|null)\b)|(?P<variable>\$\{?\w+\}?|%\w+%?)', re.I)

    def tokenize(self, s, state):
        st = s.lstrip()
        if st.startswith(("#", ";")):
            return [(0, len(s), "comment")], None
        if self.SEC.match(s):
            return [(0, len(s), "section")], None
        spans = []
        i = 0
        m = self.KEY.match(s)
        if m:
            spans.append((m.start(2), m.end(2), "key"))
            i = m.end()
        for v in self.VAL.finditer(s, i):
            spans.append((v.start(), v.end(), v.lastgroup))
        return spans, None


class Yaml(Lang):
    name = "YAML"
    ext = ("yaml", "yml", "clang-format", "clang-tidy")
    KEY = re.compile(r"^(\s*(?:-\s+)?)([^#'\"\s][^:#]*?|\"[^\"]*\"|'[^']*')(\s*:)(?=\s|$)")
    VAL = re.compile(r'(?P<comment>(?:^|\s)#.*)|(?P<string>"(?:\\.|[^"\\])*"?|\'[^\']*\'?)'
                     r'|(?P<number>\b-?\d+(?:\.\d+)?\b)|(?P<constant>\b(?:true|false|yes|no|null|~)\b)'
                     r'|(?P<decorator>[&*][\w-]+|!!?\w+)|(?P<punct>^\s*-(?=\s))|(?P<header>^(?:---|\.\.\.)\s*$)')

    def tokenize(self, s, state):
        spans = []
        i = 0
        m = self.KEY.match(s)
        if m:
            spans.append((m.start(2), m.end(2), "key"))
            i = m.end()
        for v in self.VAL.finditer(s, i if i else 0):
            if v.lastgroup == "punct":
                spans.append((v.start(), v.end(), "keyword"))
            else:
                spans.append((v.start(), v.end(), v.lastgroup))
        return spans, None


class Markdown(Lang):
    name = "Markdown"
    ext = ("md", "markdown", "mdown", "mkd", "rst")
    INLINE = re.compile(r"(?P<code>`[^`]+`)|(?P<emphasis>\*\*[^*]+\*\*|__[^_]+__|\*[^*\s][^*]*\*|_[^_\s][^_]*_)"
                        r"|(?P<link>!?\[[^\]]*\]\([^)]*\)|<https?://[^>]+>|https?://\S+)")

    def tokenize(self, s, state):
        st = s.lstrip()
        if state == "fence":
            if st.startswith(("```", "~~~")):
                return [(0, len(s), "code")], None
            return [(0, len(s), "code")], "fence"
        if st.startswith(("```", "~~~")):
            return [(0, len(s), "code")], "fence"
        if st.startswith("#"):
            return [(0, len(s), "heading")], None
        if st.startswith(">"):
            return [(0, len(s), "comment")], None
        if re.match(r"^\s*(?:[-*_]\s*){3,}$", s) or re.match(r"^\s*(?:=+|-+)\s*$", s):
            return [(0, len(s), "heading")], None
        spans = []
        m = re.match(r"^(\s*)([-*+]|\d+[.)])\s", s)
        if m:
            spans.append((m.start(2), m.end(2), "keyword"))
        if s.startswith("    ") or s.startswith("\t"):
            return [(0, len(s), "code")], None
        for v in self.INLINE.finditer(s):
            spans.append((v.start(), v.end(), v.lastgroup))
        return spans, None


class Diff(Lang):
    name = "Diff / Patch"
    ext = ("diff", "patch", "rej")

    def tokenize(self, s, state):
        if s.startswith(("+++", "---", "diff ", "index ", "Index:", "new file", "deleted file", "similarity", "rename ")):
            return [(0, len(s), "header")], None
        if s.startswith("@@"):
            return [(0, len(s), "hunk")], None
        if s.startswith("+"):
            return [(0, len(s), "added")], None
        if s.startswith("-"):
            return [(0, len(s), "removed")], None
        return [], None


class Log(Lang):
    name = "Log"
    ext = ("log", "out")
    RX = re.compile(
        r"(?P<timestamp>\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b"
        r"|\b\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\b|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d+\b)"
        r"|(?P<error>\b(?:ERROR|ERR|FATAL|CRITICAL|CRIT|FAIL(?:ED|URE)?|EMERG|ALERT|PANIC|Traceback|Exception)\b)"
        r"|(?P<warning>\b(?:WARN(?:ING)?|DEPRECATED)\b)"
        r"|(?P<info>\b(?:INFO|NOTICE|OK|SUCCESS)\b)"
        r"|(?P<debug>\b(?:DEBUG|TRACE|VERBOSE)\b)"
        r"|(?P<string>\"[^\"]*\"|'[^']*')"
        r"|(?P<link>\b(?:https?|ftp)://\S+|(?:/[\w.-]+){2,}/?)"
        r"|(?P<number>\b0x[0-9a-fA-F]+\b|\b\d+(?:\.\d+)*\b)")

    def tokenize(self, s, state):
        return [(m.start(), m.end(), m.lastgroup) for m in self.RX.finditer(s)], None


class Css(Generic):
    def __init__(self):
        super().__init__("CSS", ext=("css", "scss", "sass", "less", "qss"), line=("//",), strings=('"', "'"))
        self.rx2 = re.compile(r"(?P<property>[\w-]+)(?=\s*:[^:{]*[;}]?\s*$|\s*:\s*[^;{]*;)|(?P<number>#[0-9a-fA-F]{3,8}\b"
                              r"|-?\d+(?:\.\d+)?(?:px|pt|em|rem|%|s|ms|deg|vh|vw|ex|ch)?\b)|(?P<selector>[.#][\w-]+|::?[\w-]+)"
                              r"|(?P<keyword>@[\w-]+|!important)")

    def tokenize(self, s, state):
        spans, state2 = super().tokenize(s, state)
        covered = [(a, b) for a, b, k in spans if k in ("comment", "string")]
        out = [x for x in spans if x[2] in ("comment", "string")]
        for m in self.rx2.finditer(s):
            a, b = m.span()
            if any(ca <= a < cb for ca, cb in covered):
                continue
            out.append((a, b, m.lastgroup))
        out.sort()
        return out, state2


class Makefile(Generic):
    def __init__(self):
        super().__init__("Makefile", ext=("mk", "mak"), names=("Makefile", "makefile", "GNUmakefile"),
                         keywords="ifeq ifneq ifdef ifndef else endif include define endef export override "
                                  "unexport vpath -include sinclude", line=("#",), block=None,
                         strings=('"', "'"), variables=True)
        self.target = re.compile(r"^([\w.%/${}()-][^:=#]*?)(::?)(?!=)")
        self.var = re.compile(r"\$[({][^)}]*[)}]")

    def tokenize(self, s, state):
        spans, st = super().tokenize(s, state)
        m = self.target.match(s)
        if m and not s.startswith("\t"):
            spans.insert(0, (m.start(1), m.end(1), "function"))
        for v in self.var.finditer(s):
            spans.append((v.start(), v.end(), "variable"))
        spans.sort()
        return spans, st


# --------------------------------------------------------------------------------------------
# Language table
# --------------------------------------------------------------------------------------------

C_KW = ("auto break case char const continue default do double else enum extern float for goto if inline int "
        "long register restrict return short signed sizeof static struct switch typedef union unsigned void "
        "volatile while bool true false nullptr class namespace template typename public private protected "
        "virtual override final new delete this operator friend using try catch throw constexpr noexcept "
        "static_cast dynamic_cast reinterpret_cast const_cast explicit mutable decltype concept requires co_await "
        "co_return co_yield export import module alignas alignof thread_local")
C_TYPES = ("int8_t int16_t int32_t int64_t uint8_t uint16_t uint32_t uint64_t size_t ssize_t ptrdiff_t "
           "intptr_t uintptr_t wchar_t char16_t char32_t FILE string vector map set unordered_map "
           "unique_ptr shared_ptr QString QWidget QObject")
JS_KW = ("break case catch class const continue debugger default delete do else export extends finally for "
         "function if import in instanceof let new return super switch this throw try typeof var void while "
         "with yield async await of static get set from as true false null undefined NaN Infinity")
TS_EXTRA = ("interface type enum implements namespace declare abstract readonly private public protected "
            "keyof infer is any unknown never number string boolean symbol bigint object")
PY_KW = ("False None True and as assert async await break class continue def del elif else except finally for "
         "from global if import in is lambda nonlocal not or pass raise return try while with yield match case")
PY_BUILTINS = ("print len range int str float list dict set tuple bool bytes bytearray object type isinstance "
               "issubclass open super property staticmethod classmethod enumerate zip map filter sorted reversed "
               "min max sum abs any all iter next repr hash id dir vars getattr setattr hasattr delattr format "
               "input round divmod pow chr ord hex oct bin callable compile eval exec globals locals memoryview "
               "frozenset slice Exception ValueError TypeError KeyError IndexError OSError RuntimeError "
               "StopIteration AttributeError ImportError NotImplementedError self cls __init__ __name__ __main__")
SH_KW = ("if then else elif fi case esac for while until do done in function select time return exit break "
         "continue local export readonly declare typeset unset shift source alias set trap eval exec")
SH_BUILTINS = ("echo printf cd pwd test read cat grep sed awk find xargs sort uniq head tail cut tr wc ls cp mv "
               "rm mkdir rmdir chmod chown ln touch sudo kill sleep true false which command type")

LANGS = [
    Generic("Python", ext=("py", "pyw", "pyi", "pyx", "pxd", "gyp", "wscript", "bzl", "SConstruct"),
            names=("SConstruct", "SConscript", "BUILD", "WORKSPACE"),
            keywords=PY_KW, builtins=PY_BUILTINS, line=("#",), block=None, strings=('"', "'"), triple=True,
            decorator=True, raw_prefixes="rbufRBUF"),
    Generic("C / C++", ext=("c", "h", "cpp", "hpp", "cc", "cxx", "hh", "hxx", "ino", "cu", "cuh", "m", "mm", "inl",
                            "ipp", "tpp", "glsl", "vert", "frag", "hlsl", "metal"),
            keywords=C_KW, types=C_TYPES, preproc=True),
    Generic("C#", ext=("cs", "csx"),
            keywords=C_KW + " abstract as base checked decimal event fixed foreach implicit in interface internal "
            "is lock object out params readonly ref sbyte sealed stackalloc string uint ulong unchecked unsafe "
            "ushort var where get set value async await yield record init nameof", preproc=True),
    Generic("Java / Kotlin", ext=("java", "kt", "kts", "scala", "groovy", "gradle"),
            keywords="abstract assert boolean break byte case catch char class const continue default do double "
            "else enum extends final finally float for goto if implements import instanceof int interface long "
            "native new package private protected public return short static strictfp super switch synchronized "
            "this throw throws transient try void volatile while var record sealed permits yield true false null "
            "fun val when object companion data open internal lateinit by is in out override suspend inline",
            decorator=True),
    Generic("JavaScript / TypeScript", ext=("js", "mjs", "cjs", "jsx", "ts", "tsx", "mts", "cts", "qml", "vue",
                                            "svelte", "jsonnet", "gs"),
            keywords=JS_KW + " " + TS_EXTRA + " property signal readonly required alias component pragma",
            builtins="console window document Math JSON Object Array String Number Boolean Promise Map Set "
            "Date RegExp Error Symbol parseInt parseFloat require module exports process Qt",
            decorator=True, backtick=True),
    Generic("Go", ext=("go",), keywords="break case chan const continue default defer else fallthrough for func "
            "go goto if import interface map package range return select struct switch type var true false nil iota",
            types="bool byte complex64 complex128 error float32 float64 int int8 int16 int32 int64 rune string "
            "uint uint8 uint16 uint32 uint64 uintptr any", builtins="append cap close copy delete len make new "
            "panic print println recover", backtick=True),
    Generic("Rust", ext=("rs",), keywords="as async await break const continue crate dyn else enum extern false fn "
            "for if impl in let loop match mod move mut pub ref return self Self static struct super trait true "
            "type unsafe use where while macro_rules union", types="i8 i16 i32 i64 i128 isize u8 u16 u32 u64 u128 "
            "usize f32 f64 bool char str String Vec Option Result Box Rc Arc HashMap", decorator=False,
            strings=('"',), nested_block=True),
    Generic("Shell", ext=("sh", "bash", "zsh", "ksh", "fish", "bashrc", "zshrc", "profile", "bash_profile",
                          "bash_aliases", "command", "ebuild", "PKGBUILD"),
            names=(".bashrc", ".zshrc", ".profile", ".bash_profile", ".bash_aliases", "PKGBUILD", "APKBUILD"),
            keywords=SH_KW, builtins=SH_BUILTINS, line=("#",), block=None, strings=('"', "'"), variables=True),
    Generic("PowerShell", ext=("ps1", "psm1", "psd1"), keywords="begin break catch class continue data define do "
            "dynamicparam else elseif end exit filter finally for foreach from function if in param process "
            "return switch throw trap try until using var while workflow", line=("#",), block=("<#", "#>"),
            variables=True, case_insensitive=True),
    Generic("Batch", ext=("bat", "cmd", "nt"), keywords="echo set if else for in do goto call exit not exist "
            "defined errorlevel setlocal endlocal shift pause cls start rem title cd chdir pushd popd copy del "
            "move ren mkdir rmdir type", line=("rem ", "::", "REM ", "@rem "), block=None, strings=('"',),
            variables=True, case_insensitive=True),
    Generic("Lua", ext=("lua",), keywords="and break do else elseif end false for function goto if in local nil "
            "not or repeat return then true until while", line=("--",), block=("--[[", "]]")),
    Generic("SQL", ext=("sql", "ddl", "dml", "psql", "mysql", "sqlite"), keywords="select from where insert into "
            "values update set delete create table drop alter add column index view primary key foreign "
            "references not null unique default and or in is like between join left right inner outer full on "
            "group by order having limit offset as distinct union all exists case when then else end begin "
            "commit rollback transaction with recursive returning if replace trigger procedure function returns "
            "declare cascade asc desc count sum avg min max", types="int integer bigint smallint text varchar "
            "char boolean date timestamp time real float double numeric decimal blob serial uuid json jsonb",
            line=("--", "#"), case_insensitive=True),
    Generic("PHP", ext=("php", "phtml"), keywords="abstract and array as break callable case catch class clone const "
            "continue declare default do echo else elseif empty enddeclare endfor endforeach endif endswitch "
            "endwhile extends final finally fn for foreach function global goto if implements include "
            "include_once instanceof insteadof interface isset list match namespace new or print private "
            "protected public readonly require require_once return static switch throw trait try unset use var "
            "while xor yield true false null", line=("//", "#"), variables=True),
    Generic("Perl / Ruby", ext=("pl", "pm", "t", "rb", "rake", "gemspec"), names=("Rakefile", "Gemfile"),
            keywords="my our local sub use require package if elsif else unless while until for foreach last next "
            "redo return do def end class module begin rescue ensure yield then self nil true false and or not "
            "puts attr_accessor", line=("#",), block=None, variables=True),
    Generic("Dockerfile", ext=("dockerfile",), names=("Dockerfile", "Containerfile"), keywords="FROM RUN CMD LABEL "
            "EXPOSE ENV ADD COPY ENTRYPOINT VOLUME USER WORKDIR ARG ONBUILD STOPSIGNAL HEALTHCHECK SHELL AS",
            line=("#",), block=None, variables=True, case_insensitive=True),
    Generic("CMake", ext=("cmake",), names=("CMakeLists.txt",), keywords="if else elseif endif foreach endforeach "
            "while endwhile function endfunction macro endmacro set unset option project add_executable "
            "add_library target_link_libraries include find_package install message return",
            line=("#",), block=None, variables=True, case_insensitive=True),
    Css(), Makefile(), Markup(), Json(), Yaml(), Ini(), Markdown(), Diff(), Log(),
]
PLAIN = Lang()
BY_NAME = {l.name: l for l in LANGS}
_EXT = {}
_NAMES = {}
for _l in LANGS:
    for _e in _l.ext:
        _EXT.setdefault(_e.lower(), _l)
    for _n in _l.names:
        _NAMES[_n] = _l


def detect(path, first_lines):
    """Language for a file from its name, then its first line (shebang / markup), else plain."""
    if path:
        base = os.path.basename(path)
        if base in _NAMES:
            return _NAMES[base]
        low = base.lower()
        if low.endswith(".txt") and low.startswith("cmakelists"):
            return BY_NAME["CMake"]
        stem, ext = os.path.splitext(low)
        if ext[1:] in _EXT:
            return _EXT[ext[1:]]
        if low.startswith(".") and low[1:] in _EXT:
            return _EXT[low[1:]]
        if low in ("dockerfile", "makefile"):
            return BY_NAME["Dockerfile" if low == "dockerfile" else "Makefile"]
    head = (first_lines[0] if first_lines else "").strip()
    if head.startswith("#!"):
        for key, name in (("python", "Python"), ("bash", "Shell"), ("/sh", "Shell"), ("zsh", "Shell"),
                          ("env sh", "Shell"), ("node", "JavaScript / TypeScript"), ("perl", "Perl / Ruby"),
                          ("ruby", "Perl / Ruby"), ("lua", "Lua"), ("php", "PHP"), ("pwsh", "PowerShell")):
            if key in head:
                return BY_NAME[name]
    if head.startswith(("<?xml", "<!DOCTYPE", "<!doctype", "<html", "<svg")):
        return BY_NAME["XML / HTML"]
    if head.startswith(("diff --git", "--- ", "Index: ")):
        return BY_NAME["Diff / Patch"]
    if head[:1] in "{[" and len(first_lines) > 1 and first_lines[1].strip().startswith(('"', "{", "[")):
        return BY_NAME["JSON"]
    if head.startswith("[") and head.endswith("]") and len(head) < 80:
        return BY_NAME["INI / Config"]
    return PLAIN


# --------------------------------------------------------------------------------------------
# Highlighter with state checkpoints
# --------------------------------------------------------------------------------------------

class Highlighter:
    def __init__(self, buf, lang):
        self.buf = buf
        self.lang = lang
        self.points = {0: None}          # line -> state at the start of that line (every CHECK lines)
        buf.dirty_from = None

    def set_lang(self, lang):
        self.lang = lang
        self.points = {0: None}

    def _sync(self):
        d = getattr(self.buf, "dirty_from", None)
        if d is not None:
            self.points = {k: v for k, v in self.points.items() if k <= d}
            self.buf.dirty_from = None

    def state_at(self, line):
        """State at the start of ``line``."""
        self._sync()
        if self.lang is PLAIN:
            return None
        base = line - line % CHECK
        if base in self.points:
            start, state = base, self.points[base]
        else:
            known = [k for k in self.points if k <= line]
            start = max(known) if known else 0
            if line - start > SYNC:
                start = max(0, base - (SYNC // CHECK) * CHECK)
                state = None
                self.points[start] = None
            else:
                state = self.points.get(start)
        tok = self.lang.tokenize
        i = start
        for s in self.buf.lines_iter(start, line):
            if len(s) <= MAX_LINE:
                state = tok(s, state)[1]
            i += 1
            if i % CHECK == 0:
                self.points[i] = state
        return state

    def spans(self, line, s, state=None):
        if self.lang is PLAIN or len(s) > MAX_LINE:
            return [], None
        if state is None:
            state = self.state_at(line)
        return self.lang.tokenize(s, state)[0], state


def indent_cols(s, tab=8):
    """Width of the leading white space in columns (tab stops every ``tab``)."""
    c = 0
    for ch in s:
        if ch == " ":
            c += 1
        elif ch == "\t":
            c = (c // tab + 1) * tab
        else:
            return c, True
    return c, False                       # blank line


def indent_unit(buf, tab=8):
    """Typical indent step of a file: 2, 3, 4 or 8 columns (tab-indented files: 8)."""
    counts = {}
    tabs = 0
    prev = 0
    n = 0
    for s in buf.lines_iter(0, 4000):
        if not s.strip():
            continue
        if s.startswith("\t"):
            tabs += 1
        c, _ = indent_cols(s, tab)
        d = c - prev
        if d > 0:
            counts[d] = counts.get(d, 0) + 1
        prev = c
        n += 1
    if tabs > n // 2 and tabs:
        return tab
    if not counts:
        return 4
    best = max(counts, key=lambda d: (counts[d], -d))
    return best if best in (2, 3, 4, 8) else 4
