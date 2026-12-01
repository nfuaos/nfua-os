"""Embedding in Computer Management: the command-line half (no Qt, for an app's run.py).

Since 0.1.26 (the Qt half is `nfua_common/qt/embed.py`). Proposed, spiked and tested by the
Computer Management chat (<apps>/nfua-compmgmt: DESIGN.md, spike/RESULTS.txt); reviewed and
tested on hidden screens here (tests/hidden_embed.py).

    from nfua_common import embed
    spec = embed.parse(sys.argv)     # first thing in main(): None when not embedded; removes
                                     # --embed-into SLOT / --embed-top TOP from the list
    if spec is None:
        ... the app's usual single-instance ask / hand-over ...
    return app.main(..., embed=spec)
"""

OPTIONS = ("--embed-into", "--embed-top")


class Spec:
    """Where to appear: `slot` = the host's native window to be created in, `top` = the host's
    top-level window (dialogs are made transient for it)."""

    def __init__(self, slot, top=0):
        self.slot = int(slot)
        self.top = int(top or 0)

    def __repr__(self):
        return "embed.Spec(slot=0x%x, top=0x%x)" % (self.slot, self.top)


def parse(argv):
    """Spec when `argv` has --embed-into SLOT (and --embed-top TOP), else None. Removes the
    options (also the --opt=value form) from `argv` in place, so the app's own parsing never
    sees them; nothing after a lone "--" is looked at (a file may be named like an option).
    ValueError for a missing or bad window id."""
    found = {}
    i = 0
    while i < len(argv):
        if argv[i] == "--":
            break
        name, eq, val = str(argv[i]).partition("=")
        if name in OPTIONS:
            if not eq:
                if i + 1 >= len(argv):
                    raise ValueError("%s needs a window id" % name)
                val = argv[i + 1]
                del argv[i:i + 2]
            else:
                del argv[i]
            try:
                found[name] = int(val, 0)
            except ValueError:
                raise ValueError("%s: bad window id %r" % (name, val)) from None
            if found[name] <= 0:
                raise ValueError("%s: bad window id %r" % (name, val))
            continue
        i += 1
    if "--embed-into" not in found:
        return None
    return Spec(found["--embed-into"], found.get("--embed-top", 0))
