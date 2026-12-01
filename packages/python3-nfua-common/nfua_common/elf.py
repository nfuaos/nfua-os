"""What an ELF program file is marked as needing (0.2.37; standard library only, read only).

    elf.isa_needed("/usr/bin/x")   # 1-4: the x86-64 level in its GNU property note, or None

The build tools write the GNU property note "x86 ISA needed" (x86-64 baseline / v2 / v3 / v4)
into a file built for a level; the system's loader reads the same note and refuses to start a
file whose level the processor lacks ("CPU ISA level is lower than required"), so a marked file
really cannot run on an older processor. A file built for AVX2 WITHOUT the marker is not found
here. Only the ELF header, the program headers and the note segments are read (64-bit
little-endian x86-64 files only). Moved in from Programs and Features (cpucheck.py isa_needed).
Compare with nfua_common.cpu.x86_level(cpu.flags()).
"""
import os
import struct

PT_NOTE, PT_GNU_PROPERTY = 4, 0x6474E553
NT_GNU_PROPERTY_TYPE_0 = 5
GNU_PROPERTY_X86_ISA_1_NEEDED = 0xC0008002
MAX_NOTES = 1 << 16
MAX_PHNUM = 512

_cache = {}


def isa_needed(path):
    """The x86-64 level (1-4) a 64-bit x86 ELF file is marked as needing, or None (no marker,
    not such a file, not readable). Answers are kept per (path, mtime, size)."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (path, st.st_mtime_ns, st.st_size)
    if key in _cache:
        return _cache[key]
    out = None
    try:
        with open(path, "rb") as f:
            out = _isa_needed(f, st.st_size)
    except (OSError, struct.error, ValueError):
        out = None
    _cache[key] = out
    return out


def _isa_needed(f, size):
    h = f.read(64)
    if len(h) < 64 or h[:4] != b"\x7fELF" or h[4] != 2 or h[5] != 1:   # ELF, 64-bit, little-endian
        return None
    if struct.unpack_from("<H", h, 18)[0] != 62:                       # EM_X86_64
        return None
    phoff, = struct.unpack_from("<Q", h, 32)
    phentsize, phnum = struct.unpack_from("<HH", h, 54)
    if phentsize < 56 or phnum == 0 or phnum > MAX_PHNUM or phoff + phentsize * phnum > size:
        return None
    f.seek(phoff)
    ph = f.read(phentsize * phnum)
    segs = []
    for i in range(phnum):
        p_type, _flags, p_offset, _va, _pa, p_filesz = struct.unpack_from("<IIQQQQ", ph, i * phentsize)
        if p_type in (PT_NOTE, PT_GNU_PROPERTY) and 0 < p_filesz <= MAX_NOTES and p_offset + p_filesz <= size:
            segs.append((p_type != PT_GNU_PROPERTY, p_offset, p_filesz))
    for _order, off, n in sorted(segs):          # the property segment first, then the notes
        f.seek(off)
        lvl = _notes(f.read(n))
        if lvl is not None:
            return lvl
    return None


def _notes(buf):
    i = 0
    while i + 12 <= len(buf):
        namesz, descsz, ntype = struct.unpack_from("<III", buf, i)
        name_at = i + 12
        desc_at = name_at + ((namesz + 3) & ~3)
        nxt = desc_at + ((descsz + 7) & ~7)        # 64-bit property notes are 8-byte aligned
        if desc_at + descsz > len(buf):
            return None
        if ntype == NT_GNU_PROPERTY_TYPE_0 and buf[name_at:name_at + namesz] == b"GNU\0":
            j, end = desc_at, desc_at + descsz
            while j + 8 <= end:
                pr_type, pr_size = struct.unpack_from("<II", buf, j)
                if pr_type == GNU_PROPERTY_X86_ISA_1_NEEDED and pr_size >= 4 and j + 8 + 4 <= end:
                    bits, = struct.unpack_from("<I", buf, j + 8)
                    return max((k + 1 for k in range(4) if bits & (1 << k)), default=None)
                j += 8 + ((pr_size + 7) & ~7)
        i = max(nxt, i + 12)
    return None
