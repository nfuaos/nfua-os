"""Exact edits of Steam's text KeyValues files: one value changed, one key added or removed, and
every other byte of the file left as it was (tabs, order, comments, unknown keys, odd bytes).

    doc = Doc(raw_bytes)
    doc.find("UserLocalConfigStore", "Software", "Valve", "Steam", "apps")   -> Block or None
    doc.set_value(block, "LaunchOptions", text)     # replace / add (with the siblings' indentation)
    doc.add_block(parent, "2357570")                # an empty child block, returns it (pending)
    doc.remove_key(block, "LaunchOptions")          # the whole line
    doc.remove_block(parent, "2357570")             # key line .. closing brace line
    new_raw = doc.result()

Edits are collected and applied at the end (from the back), so positions stay valid. Keys are
compared without case, the last of equal keys counts (as in Steam). Strings are written the way
Steam writes them: inside quotes, with \\ and \" escaped.
"""
import re

_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])|//[^\n]*|\[[^\]\n]*\]|([^\s"{}\[\]]+)')
_ESC = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}


def unescape(s):
    if "\\" not in s:
        return s
    return re.sub(r"\\(.)", lambda m: _ESC.get(m.group(1), m.group(1)), s)


def escape(s):
    return str(s).replace("\\", "\\\\").replace('"', '\\"')


class Block:
    __slots__ = ("key", "key_start", "open", "close", "items", "new", "parent")

    def __init__(self, key, key_start, open_pos, parent=None):
        self.key, self.key_start, self.open, self.close = key, key_start, open_pos, None
        self.items = []          # (key, kind, payload, key_start): kind "value" -> (text, val_start, val_end)
        self.new = None          # text of a block made by add_block (not in the file yet)
        self.parent = parent

    def child(self, key, kind=None):
        low = key.lower()
        found = None
        for k, knd, payload, _ks in self.items:
            if k.lower() == low and (kind is None or knd == kind):
                found = (knd, payload)
        return found

    def block(self, key):
        c = self.child(key, "block")
        return c[1] if c else None

    def value(self, key):
        c = self.child(key, "value")
        return c[1][0] if c else None


class Doc:
    def __init__(self, raw):
        self.raw = raw
        self.text = raw.decode("utf-8", "surrogateescape")
        self.edits = []          # (start, end, replacement)
        self.root = self._parse()

    def _parse(self):
        t = self.text
        root = Block("", -1, -1)
        root.close = len(t)
        stack = [root]
        key = None
        for m in _TOKEN.finditer(t):
            q, b, bare = m.group(1), m.group(2), m.group(3)
            if b == "{":
                blk = Block(key[0] if key else "", key[1] if key else m.start(), m.start(), stack[-1])
                if key is not None:
                    stack[-1].items.append((key[0], "block", blk, key[1]))
                stack.append(blk)
                key = None
            elif b == "}":
                if len(stack) > 1:
                    stack[-1].close = m.start()
                    stack.pop()
                key = None
            elif q is not None or bare is not None:
                if key is None:
                    key = (unescape(q) if q is not None else bare, m.start())
                else:
                    span = (m.start(1), m.end(1)) if q is not None else (m.start(), m.end())
                    val = unescape(q) if q is not None else bare
                    stack[-1].items.append((key[0], "value", (val, span[0], span[1], q is not None), key[1]))
                    key = None
        for blk in stack[1:]:          # unclosed blocks end at the end of the file
            blk.close = len(t)
        return root

    def find(self, *path):
        cur = self.root
        for k in path:
            cur = cur.block(k) if cur is not None else None
        return cur

    # --- layout helpers
    def _line_start(self, pos):
        return self.text.rfind("\n", 0, pos) + 1

    def _indent_at(self, pos):
        ls = self._line_start(pos)
        m = re.match(r"[ \t]*", self.text[ls:pos])
        return m.group(0) if m and ls + len(m.group(0)) == pos else ""

    def _child_indent(self, blk):
        for _k, _kind, _p, ks in blk.items:
            ind = self._indent_at(ks)
            if ind or self._line_start(ks) == ks:
                return ind
        return (self._indent_at(blk.key_start) if blk.key_start >= 0 else "") + "\t"

    def _sep(self, blk):
        """The gap between a key and its value as the block's siblings write it (Steam: two tabs)."""
        for _k, kind, p, ks in blk.items:
            if kind == "value":
                m = re.match(r'"(?:[^"\\]|\\.)*"([ \t]+)', self.text[ks:])
                if m:
                    return m.group(1)
        return "\t\t"

    def _insert_pos(self, blk):
        """Start of the line holding BLK's closing brace (new lines go right above it)."""
        if blk.close is None or blk.close >= len(self.text):
            return len(self.text)
        ls = self._line_start(blk.close)
        if self.text[ls:blk.close].strip():         # brace shares its line with something: insert before it
            return blk.close
        return ls

    # --- edits
    def set_value(self, blk, key, text):
        """Replace the value of KEY in BLK, or add the key at the end of BLK. Returns "set" / "added"."""
        if blk.new is not None:
            blk.new.append((key, text))
            return "added"
        c = blk.child(key, "value")
        if c:
            _v, s, e, quoted = c[1]
            self.edits.append((s, e, escape(text) if quoted else '"%s"' % escape(text)))
            return "set"
        ind = self._child_indent(blk)
        line = '%s"%s"%s"%s"\n' % (ind, escape(key), self._sep(blk), escape(text))
        pos = self._insert_pos(blk)
        if pos == blk.close:
            line = "\n" + line + self._indent_at(blk.key_start) if blk.key_start >= 0 else line
        self.edits.append((pos, pos, line))
        return "added"

    def add_block(self, parent, key):
        """A new child block (written at result() with what was set in it)."""
        blk = Block(key, -1, -1, parent)
        blk.new = []
        self.edits.append((self._insert_pos(parent), None, blk))
        blk.key_start = parent          # remembered for the indentation
        return blk

    def _line_span(self, start, end):
        """(line start, line end incl. newline) when START..END is alone on its line, else None."""
        ls = self._line_start(start)
        le = self.text.find("\n", end)
        le = len(self.text) if le < 0 else le + 1
        if self.text[ls:start].strip() or self.text[end:le].strip():
            return None
        return ls, le

    def remove_key(self, blk, key):
        c = None
        for k, kind, p, ks in blk.items:
            if kind == "value" and k.lower() == key.lower():
                c = (p, ks)
        if not c:
            return False
        (_v, _s, e, quoted), ks = c
        end = e + (1 if quoted else 0)
        span = self._line_span(ks, end) or (ks, end)
        self.edits.append((span[0], span[1], ""))
        return True

    def remove_block(self, parent, key):
        b = None
        for k, kind, p, ks in parent.items:
            if kind == "block" and k.lower() == key.lower():
                b = p
        if b is None or b.close is None:
            return False
        span = self._line_span(b.key_start, b.close + 1)
        if span is None:
            ls = self._line_start(b.key_start)
            le = self.text.find("\n", b.close)
            span = (ls, len(self.text) if le < 0 else le + 1)
        self.edits.append((span[0], span[1], ""))
        return True

    def result(self):
        """The new file as bytes (the original bytes when nothing was edited)."""
        if not self.edits:
            return self.raw
        out = self.text
        for start, end, rep in sorted(self.edits, key=lambda e: e[0], reverse=True):
            if isinstance(rep, Block):
                parent = rep.key_start
                ind = self._child_indent(parent)
                sep = self._sep(parent) if any(kind == "value" for _k, kind, _p, _s in parent.items) else "\t\t"
                body = "".join('%s\t"%s"%s"%s"\n' % (ind, escape(k), sep, escape(v)) for k, v in rep.new)
                rep = '%s"%s"\n%s{\n%s%s}\n' % (ind, escape(rep.key), ind, body, ind)
                end = start
            out = out[:start] + rep + out[end:]
        return out.encode("utf-8", "surrogateescape")
