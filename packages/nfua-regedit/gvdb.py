"""A small read-only reader of GVDB files (the format of dconf's databases, ~/.config/dconf/user
and /etc/dconf/db/*), so the Registry Editor can show dconf without the `dconf` command, which
this PC does not have. Standard library + GLib's GVariant (gi) for the values.

    read(path) -> {"/org/gnome/foo/key": GLib.Variant, ...}   (keys only, no directories)

Format (glib gvdb/gvdb-format.h): a 24 byte header "GVariant" + version + options + root
pointer; a hash table = bloom words + buckets + 24 byte items (hash, parent, key start, key size,
type, value pointer); an item's full name is its parent's full name + its own key. Type 'v' is a
serialised variant, 'L' a list of children, 'H' a nested table. Little-endian files only (as this
PC writes them); a byte-swapped file is read as empty."""

import struct

SIGNATURE = b"GVariant"


class Bad(Exception):
    pass


def _items(data, start, end):
    if end - start < 8:
        return []
    bloom_raw, n_buckets = struct.unpack_from("<II", data, start)
    n_bloom = bloom_raw & ((1 << 27) - 1)
    pos = start + 8 + 4 * n_bloom + 4 * n_buckets
    out = []
    while pos + 24 <= end:
        h, parent, kstart, ksize, typ, _u, vstart, vend = struct.unpack_from("<IIIHcBII", data, pos)
        out.append({"parent": parent, "key": data[kstart:kstart + ksize].decode("utf-8", "replace"),
                    "type": typ.decode("latin-1"), "value": (vstart, vend)})
        pos += 24
    return out


def raw_table(data):
    """{full name: (type, (start, end))} of the root table."""
    if len(data) < 24 or data[:8] != SIGNATURE:
        raise Bad("not a GVDB file")
    _ver, _opt, rstart, rend = struct.unpack_from("<IIII", data, 8)
    if not (24 <= rstart <= rend <= len(data)):
        raise Bad("bad root pointer")
    items = _items(data, rstart, rend)
    names = {}

    def full(i, depth=0):
        if i in names:
            return names[i]
        it = items[i]
        name = it["key"]
        if it["parent"] != 0xFFFFFFFF and it["parent"] < len(items) and depth < 64:
            name = full(it["parent"], depth + 1) + name
        names[i] = name
        return name

    return {full(i): (it["type"], it["value"]) for i, it in enumerate(items)}


def read(path):
    """{key path: GLib.Variant} of a dconf database file; {} when it is missing or empty."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return {}
    if not data:
        return {}
    from gi.repository import GLib
    out = {}
    for name, (typ, (s, e)) in raw_table(data).items():
        if typ != "v" or name.endswith("/") or not (0 <= s <= e <= len(data)):
            continue
        try:
            v = GLib.Variant.new_from_bytes(GLib.VariantType.new("v"), GLib.Bytes.new(data[s:e]), False)
            out[name] = v.get_variant()
        except Exception:                      # noqa: BLE001  a damaged value: leave it out
            continue
    return out
