"""Tiny stand-in program files: a 64-bit x86 ELF header, two program headers (PT_NOTE and
PT_GNU_PROPERTY) and one GNU property note "x86 ISA needed" with the given level. Never run,
only read (nfua_common.elf.isa_needed, readelf -n)."""

import struct

LEVEL_BITS = {1: 1, 2: 2, 3: 4, 4: 8}          # GNU_PROPERTY_X86_ISA_1_BASELINE / V2 / V3 / V4


def elf(level=None, machine=62, cls=2):
    """Bytes of a stub ELF file; level None = no marker at all."""
    if level is None:
        desc = struct.pack("<II", 0xC0000002, 4) + struct.pack("<I", 3) + b"\0" * 4   # x86 features only
    else:
        desc = struct.pack("<II", 0xC0008002, 4) + struct.pack("<I", LEVEL_BITS[level]) + b"\0" * 4
    note = struct.pack("<III", 4, len(desc), 5) + b"GNU\0" + desc
    phnum, phoff = 2, 64
    noff = phoff + 56 * phnum
    ident = b"\x7fELF" + bytes([cls, 1, 1, 0]) + b"\0" * 8
    head = ident + struct.pack("<HHIQQQIHHHHHH", 2, machine, 1, 0, phoff, 0, 0, 64, 56, phnum, 64, 0, 0)
    ph = b""
    for p_type in (4, 0x6474E553):
        ph += struct.pack("<IIQQQQQQ", p_type, 4, noff, 0, 0, len(note), len(note), 8)
    return head + ph + note


def write(path, level=None, **kw):
    import os
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(elf(level, **kw))
    os.chmod(path, 0o755)
    return path
