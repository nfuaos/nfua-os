"""The notes on disk, the settings and the gate (standard library + nfua_common's neutral parts).

  notes     ~/.local/share/nfua/sticky/notes/<id>.json    one file per note, atomic writes
  settings  ~/.config/nfua/sticky/settings.json           (cli keys below; --get / --set)

A note file:
  {"version": 1, "id": "...", "html": "<rich text>", "text": "plain text (search, list)",
   "colour": "yellow", "geometry": [x, y, w, h] | null (device pixels), "open": true,
   "on_top": false, "created": 1800000000.0, "modified": 1800000000.0, "deleted": null | time}

A file that cannot be read is never overwritten or removed: it is left as it is and counted
as "unreadable" (the list says so), so nothing is lost by a bad write elsewhere.
"""
import html as _html
import json
import os
import re
import time
import uuid

from nfua_common import automation, cli, config, paths

from . import APP, KEEP_DELETED_DAYS, SHORT

FORMAT = 1
COLOURS = ("yellow", "green", "pink", "purple", "blue", "grey")
COLOUR_NAMES = {"yellow": "Yellow", "green": "Green", "pink": "Pink", "purple": "Purple",
                "blue": "Blue", "grey": "Grey"}
GATE_TEXT = ("Started from a %s (%s variables): Sticky Notes only reads here. "
             "To write notes, open Sticky Notes yourself."
             % (automation.label(), "/".join(automation.prefixes())))
_ID = re.compile(r"^[0-9a-f]{8,40}$")

KEYS = {
    "theme": cli.Word("follow", ("follow", "light", "dark"),
                      "look: follow the apps setting, or pinned light / dark"),
    "colour": cli.Word("yellow", COLOURS, "colour of a new note"),
    "tray": cli.Bool(True, "the tray entry (New note, Notes list); with it on, Sticky Notes stays "
                           "running while no note is open"),
    "restore": cli.Bool(True, "open the notes that were open at sign-in"),
    "font_size": cli.Int(12, 9, 28, "text size of the notes (px at 100 %)"),
}


# ---- the gate ------------------------------------------------------------------------------
def gate(env=None):
    """None when notes may be written, else the reason they are not."""
    env = os.environ if env is None else env
    if automation.in_environ(env):
        return GATE_TEXT
    if env.get("NFUA_STICKY_READONLY"):
        return "Read-only mode ($NFUA_STICKY_READONLY): nothing is written."
    return None


def peer_gate(pid, proc="/proc"):
    """The gate for a client on the command socket, checking the client and its process tree.
    Fails closed on invalid PIDs, unreadable /proc entries for this user, loops, or excessive depth."""
    if pid == os.getpid():
        return None
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        return GATE_TEXT
    uid = os.geteuid()
    seen = set()
    cur = pid
    while cur > 1:
        if cur in seen or len(seen) >= automation.MAX_DEPTH:
            return GATE_TEXT
        seen.add(cur)
        base = os.path.join(proc, str(cur))
        try:
            with open(os.path.join(base, "environ"), "rb") as f:
                raw = f.read()
        except OSError:
            if cur == pid or uid == 0:
                return GATE_TEXT
            try:
                st = os.stat(base)
            except OSError:
                return GATE_TEXT
            if st.st_uid == uid:
                return GATE_TEXT
        else:
            if automation.env_keys(raw):
                return GATE_TEXT
        try:
            with open(os.path.join(base, "stat"), "rb") as f:
                stat = f.read()
            ppid = int(stat[stat.rindex(b")") + 2:].split()[1])
        except (OSError, ValueError, IndexError):
            return GATE_TEXT
        if ppid <= 0:
            return GATE_TEXT
        cur = ppid
    return None


# ---- settings ------------------------------------------------------------------------------
def settings_path():
    return paths.config_dir(SHORT, "settings.json")


def settings():
    """Effective settings (defaults + file; a bad value = its default)."""
    return cli.effective(KEYS, config.cached(settings_path()))


# ---- notes -----------------------------------------------------------------------------------
def notes_dir(create=False):
    d = paths.data_dir(SHORT, "notes")
    if create:
        os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def note_path(nid):
    if not _ID.match(nid or ""):
        raise ValueError("not a note id: %r" % (nid,))
    return os.path.join(notes_dir(), nid + ".json")


def new_id():
    return uuid.uuid4().hex[:16]


def text_to_html(text):
    """Plain text as the rich text of a note (lines kept)."""
    return "<br>".join(_html.escape(line) for line in (text or "").split("\n"))


def new_note(text="", colour=None, geometry=None, now=None):
    now = time.time() if now is None else now
    return {"version": FORMAT, "id": new_id(), "html": text_to_html(text) if text else "",
            "text": text or "", "colour": colour if colour in COLOURS else settings()["colour"],
            "geometry": geometry, "open": True, "on_top": False, "created": now, "modified": now,
            "deleted": None}


def clean(d):
    """A note dict with every field present and of the right kind (None: not a note)."""
    if not isinstance(d, dict) or not _ID.match(str(d.get("id", ""))):
        return None
    g = d.get("geometry")
    if not (isinstance(g, list) and len(g) == 4 and all(isinstance(v, (int, float)) for v in g)):
        g = None
    num = lambda v, dflt: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else dflt  # noqa: E731
    created = num(d.get("created"), 0.0)
    return {"version": FORMAT, "id": d["id"], "html": str(d.get("html") or ""),
            "text": str(d.get("text") or ""),
            "colour": d.get("colour") if d.get("colour") in COLOURS else COLOURS[0],
            "geometry": [int(v) for v in g] if g else None, "open": bool(d.get("open", True)),
            "on_top": bool(d.get("on_top", False)), "created": created,
            "modified": num(d.get("modified"), created),
            "deleted": num(d.get("deleted"), None) if d.get("deleted") is not None else None}


def save(note):
    """Write one note atomically (fsync'd). Refused by the gate."""
    why = gate()
    if why:
        raise PermissionError(why)
    notes_dir(create=True)
    config.atomic_write(note_path(note["id"]), clean(note))


def load_all():
    """(notes, unreadable file names): every readable note, newest change first."""
    out, bad = [], []
    try:
        names = sorted(os.listdir(notes_dir()))
    except OSError:
        names = []
    for n in names:
        if not n.endswith(".json"):
            continue
        p = os.path.join(notes_dir(), n)
        try:
            with open(p, encoding="utf-8") as f:
                d = clean(json.load(f))
        except (OSError, ValueError):
            d = None
        if d is None or d["id"] + ".json" != n:
            bad.append(n)
            continue
        out.append(d)
    out.sort(key=lambda d: -d["modified"])
    return out, bad


def load(nid):
    try:
        with open(note_path(nid), encoding="utf-8") as f:
            return clean(json.load(f))
    except (OSError, ValueError):
        return None


def remove_file(nid):
    """Remove a note for good (only from "Recently deleted", or an empty note). Gated."""
    why = gate()
    if why:
        raise PermissionError(why)
    try:
        os.remove(note_path(nid))
        return True
    except FileNotFoundError:
        return False


def purge(notes, now=None):
    """Remove the notes deleted more than KEEP_DELETED_DAYS ago; returns their ids."""
    now = time.time() if now is None else now
    gone = []
    if gate():
        return gone
    for d in notes:
        if d["deleted"] is not None and now - d["deleted"] > KEEP_DELETED_DAYS * 86400:
            if remove_file(d["id"]):
                gone.append(d["id"])
    return gone


_BODY_FONT = re.compile(r"(<body[^>]*style=\"[^\"]*?)\s*font-(?:family|size|weight|style):[^;\"]*;?", re.I)


def clean_html(html):
    """Rich text without the document-wide font (that comes from the settings and the scale, so
    a note written at 200 % does not keep doubled letters at 100 %)."""
    prev = None
    while prev != html:
        prev, html = html, _BODY_FONT.sub(r"\1", html)
    return html


def is_empty(note):
    return not (note.get("text") or "").strip()


def title(note, limit=60):
    """The first non-empty line of a note (the list shows it)."""
    for line in (note.get("text") or "").splitlines():
        line = line.strip()
        if line:
            return line if len(line) <= limit else line[:limit - 1].rstrip() + "…"
    return ""


def matches(note, query):
    q = (query or "").strip().casefold()
    return not q or all(w in (note.get("text") or "").casefold() for w in q.split())


def listing(notes=None, bad=None):
    """The read-only JSON view (`--list --json`): no rich text, the plain text only."""
    if notes is None:
        notes, bad = load_all()
    rows = [{"id": d["id"], "title": title(d), "text": d["text"], "colour": d["colour"],
             "open": d["open"] and d["deleted"] is None, "on_top": d["on_top"],
             "created": d["created"], "modified": d["modified"], "deleted": d["deleted"]}
            for d in notes]
    return {"app": APP, "notes": [r for r in rows if r["deleted"] is None],
            "recently_deleted": [r for r in rows if r["deleted"] is not None],
            "unreadable": list(bad or []), "folder": notes_dir()}
