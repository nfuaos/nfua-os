"""Inline completion and semantic suggestions: history first, then known names (familiar names,
.desktop ids/names/keywords, mounted drive labels, commands on PATH), then paths (the folder's
contents after a '/'). Standard library only.

    c = Completer(ctx, history)
    c.complete("note")      -> "notepad"   (a candidate that starts with the text, or None)
    c.suggest("torrent")    -> [{"label": ..., "detail": ..., "run_text": ..., "kind": ...}, ...]
"""

import difflib
import json
import os
import re

import wire  # noqa: E402
from nfua_common import paths

from resolver import expand_path


def _unescape_mount(s):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)


def _explorer_letters(ctx):
    """Best-effort {key: 'G:'} map from nfua-explorer config if present."""
    p = os.path.join(ctx.xdg_config(), "nfua", "explorer", "config.json")
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        letters = d.get("letters")
        if isinstance(letters, dict):
            return {str(k).lower(): str(v).rstrip(":/").upper() + ":" for k, v in letters.items() if v}
    except (OSError, ValueError):
        pass
    return {}


def mounted_drives(ctx):
    """[(display_label, mount_point)] for removable/data drives mounted under /run/media, /media, /mnt."""
    mounts_file = ctx.env.get("NFUA_RUN_MOUNTS") or "/proc/self/mounts"
    letters = _explorer_letters(ctx)
    seen = set()
    out = []
    try:
        with open(mounts_file, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    for line in lines:
        parts = line.split()
        if len(parts) < 3:
            continue
        src, mp, fstype = _unescape_mount(parts[0]), _unescape_mount(parts[1]), parts[2]
        if fstype in ("autofs", "proc", "sysfs", "tmpfs", "devtmpfs", "cgroup2", "overlay"):
            continue
        if not mp.startswith(("/run/media/", "/media/", "/mnt/")):
            continue
        if mp in seen or mp == "/mnt":
            continue
        seen.add(mp)
        name = os.path.basename(mp.rstrip("/")) or mp
        letter = letters.get(name.lower()) or letters.get(mp.lower()) or letters.get(src.lower())
        label = "%s (%s)" % (name, letter) if letter else name
        out.append((label, mp))
    return out


class Completer:
    def __init__(self, ctx, history=()):
        self.ctx = ctx
        self.history = list(history)
        self._names = None
        self._drives = None
        self._cmds = None

    def drives(self):
        if self._drives is None:
            self._drives = mounted_drives(self.ctx)
        return self._drives

    def path_commands(self):
        if self._cmds is not None:
            return self._cmds
        cmds = set()
        for d in (self.ctx.env.get("PATH") or "").split(":"):
            try:
                for n in os.listdir(d or "."):
                    if not n.startswith("."):
                        cmds.add(n)
            except OSError:
                pass
        self._cmds = sorted(cmds, key=lambda x: (len(x), x))
        return self._cmds

    def names(self):
        """Known command names, short ones first (built once, on the first keystroke)."""
        if self._names is not None:
            return self._names
        seen = set()
        out = []

        def add(n):
            if n and n not in seen:
                seen.add(n)
                out.append(n)
        for n in sorted(self.ctx.section("names"), key=len):
            add(n)
        for e in self.ctx.desktop_entries():
            if e.get("NoDisplay", "").lower() != "true":
                add(e["id"].lower())
        for n in self.path_commands():
            add(n)
        self._names = out
        return out

    def name_set(self):
        if getattr(self, "_set", None) is None:
            self._set = {n.lower() for n in self.names()}
        return self._set

    def complete(self, text):
        if not text:
            return None
        low = text.lower()
        if any(h.lower() == low for h in self.history):
            return None                              # typed in full: nothing to add
        for h in self.history:
            if h.lower().startswith(low) and len(h) > len(text):
                return h
        if "/" in text or text.startswith("~") or text.startswith("$"):
            return self.complete_path(text)
        if " " in text:
            return None
        if low in self.name_set():
            return None
        for n in self.names():
            if n.lower().startswith(low) and len(n) > len(text):
                return n
        for e in self.ctx.desktop_entries():
            if e.get("NoDisplay", "").lower() == "true":
                continue
            name = e.get("Name", "")
            if name.lower().startswith(low) and len(name) > len(text):
                return name
        for label, _mp in self.drives():
            if label.lower().startswith(low) and len(label) > len(text):
                return label
        return None

    def suggest(self, text, limit=6, fuzzy=False):
        """Semantic matches across .desktop Name/GenericName/Keywords, mounted drive labels,
        and names.toml aliases. Returns [{label, detail, run_text, kind}]."""
        q = (text or "").strip()
        if not q or len(q) < 2 or "/" in q or q.startswith(("~", "$", "\\\\")):
            return []
        low = q.lower()
        scored = []
        seen_run = set()

        def add(score, label, detail, run_text, kind):
            key = run_text.lower()
            if key in seen_run:
                return
            seen_run.add(key)
            scored.append((score, label.lower(), {"label": label, "detail": detail,
                                                  "run_text": run_text, "kind": kind}))

        for e in self.ctx.desktop_entries():
            if e.get("NoDisplay", "").lower() == "true":
                continue
            name = e.get("Name") or e["id"]
            gen = e.get("GenericName", "")
            kws = [k.strip() for k in e.get("Keywords", "").split(";") if k.strip()]
            did = e["id"]
            nlow, dlow, glow = name.lower(), did.lower(), gen.lower()
            klows = [k.lower() for k in kws]
            score = None
            if nlow == low or dlow == low:
                score = 0
            elif nlow.startswith(low) or dlow.startswith(low):
                score = 1
            elif any(w.startswith(low) for w in nlow.split()):
                score = 2
            elif low in nlow or low in dlow:
                score = 3
            elif any(k == low for k in klows) or glow == low:
                score = 4
            elif any(low in k for k in klows) or (glow and low in glow):
                score = 5
            if score is not None:
                detail = gen or did
                add(score, name, detail, did, "launcher")

        for label, mp in self.drives():
            llow = label.lower()
            base = os.path.basename(mp.rstrip("/")).lower()
            score = None
            if llow == low or base == low:
                score = 0
            elif llow.startswith(low) or base.startswith(low):
                score = 1
            elif low in llow:
                score = 3
            if score is not None:
                add(score, label, mp, mp, "drive")

        for alias, spec in sorted(self.ctx.section("names").items()):
            alow = alias.lower()
            if "unavailable" in spec:
                continue
            app_key = spec.get("app", "")
            if app_key and not self.ctx.app(app_key):
                continue
            if alow == low:
                continue
            if alow.startswith(low):
                add(2, alias, spec.get("page") or app_key or "Command alias", alias, "alias")
            elif low in alow:
                add(6, alias, spec.get("page") or app_key or "Command alias", alias, "alias")

        if fuzzy and len(scored) < limit:
            pool = {}
            for e in self.ctx.desktop_entries():
                if e.get("NoDisplay", "").lower() != "true":
                    name = e.get("Name") or e["id"]
                    pool.setdefault(name.lower(), (name, e.get("GenericName") or e["id"], e["id"], "launcher"))
                    pool.setdefault(e["id"].lower(), (name, e.get("GenericName") or e["id"], e["id"], "launcher"))
            for label, mp in self.drives():
                base = os.path.basename(mp.rstrip("/")).lower()
                pool.setdefault(base, (label, mp, mp, "drive"))
            for alias, spec in self.ctx.section("names").items():
                if "unavailable" in spec:
                    continue
                app_key = spec.get("app", "")
                if app_key and not self.ctx.app(app_key):
                    continue
                pool.setdefault(alias.lower(), (alias, spec.get("page") or app_key or "Alias", alias, "alias"))
            for cmd in self.path_commands():
                pool.setdefault(cmd.lower(), (cmd, "Command on PATH", cmd, "command"))
            for hit in difflib.get_close_matches(low, list(pool.keys()), n=limit * 2, cutoff=0.55):
                lbl, det, rt, knd = pool[hit]
                add(8, lbl, det, rt, knd)

        scored.sort(key=lambda x: (x[0], x[1]))
        return [x[2] for x in scored[:limit]]

    def complete_path(self, text):
        """'~/Dow' -> '~/Downloads': the typed folder part is kept as typed."""
        head, _, part = text.rpartition("/")
        folder = expand_path(head or "/", self.ctx) if head or text.startswith("/") else self.ctx.home
        if not head and text.startswith("~"):
            return None
        try:
            entries = sorted(os.listdir(folder), key=lambda n: (n.startswith("."), n.lower()))
        except OSError:
            return None
        if not part.startswith("."):
            entries = [e for e in entries if not e.startswith(".")]
        for e in entries:
            if e.startswith(part) and len(e) > len(part):
                return head + "/" + e
        lp = part.lower()
        for e in entries:
            if e.lower().startswith(lp) and len(e) > len(part):
                return head + "/" + e
        return None


def suggest_for_miss(text, ctx, limit=3):
    """Up to `limit` (3) 'Did you mean...?' suggestions on an unrecognized command miss."""
    return Completer(ctx).suggest(text, limit=limit, fuzzy=True)
