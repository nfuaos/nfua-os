"""Tiny synthetic NTFS images for the tests (no mkntfs, no root, no loop device): just the
structures the reader looks at, laid out as Windows lays them out.

    build(path, hiber=None|"HIBR"|"wake"|"zero"|"short", unclean=False, dirty=False,
          large_index=False, attr_list=False, chkd=False, empty_log=False,
          index_block=None, sparse_index=0, boot_index=1)
                                   index_block: the root index's block-size field (crafted values);
                                   sparse_index: the root's $INDEX_ALLOCATION is ONE sparse run of that
                                   many clusters (implies large_index); boot_index: the boot sector's
                                   clusters-per-index-block byte (signed: -N = 2**N bytes)
    rebuild(path, **changes)       the same image with some facts changed (the stand-in udisks'
                                   Repair = ntfsfix: journal reset, dirty mark cleared)
    options(path)                  the facts an image was built with (<path>.json)

Layout (cluster 4096, MFT record 1024, index block 4096):
    LCN 0 boot sector · LCN 4-19 $MFT (64 records) · LCN 20-23 $LogFile (two restart pages)
    LCN 24-25 root index blocks · LCN 30-31 hiberfil.sys data
"""

import json
import struct

CL = 4096
REC = 1024
MFT_LCN = 4
LOG_LCN = 20
IDX_LCN = 24
HIB_LCN = 30
SIZE = 32 * CL


def _runs(lcn, length):
    def le(n, signed=False):
        for k in range(1, 9):
            try:
                return n.to_bytes(k, "little", signed=signed)
            except OverflowError:
                continue
    ln, off = le(length), le(lcn, True)
    return bytes([len(off) << 4 | len(ln)]) + ln + off + b"\0"


def _align(b, n=8):
    return b + b"\0" * (-len(b) % n)


def resident(atype, value, name=""):
    nm = name.encode("utf-16-le")
    hdr_len = 0x18
    voff = _align(b"\0" * (hdr_len + len(nm)))
    voff = len(voff)
    body = bytearray(voff + len(value))
    struct.pack_into("<IIBBHHH", body, 0, atype, 0, 0, len(name), hdr_len if name else 0, 0, 0)
    struct.pack_into("<IHBB", body, 0x10, len(value), voff, 0, 0)
    body[hdr_len:hdr_len + len(nm)] = nm
    body[voff:voff + len(value)] = value
    body = _align(bytes(body))
    body = bytearray(body)
    struct.pack_into("<I", body, 4, len(body))
    return bytes(body)


def _sparse_run(length):
    ln = length.to_bytes(max(1, (length.bit_length() + 7) // 8), "little")
    return bytes([len(ln)]) + ln + b"\0"           # high nibble 0: no LCN = a sparse run


def nonresident(atype, lcn, clusters, data_size, name="", lowest_vcn=0, sparse=False):
    nm = name.encode("utf-16-le")
    mp = len(_align(b"\0" * (0x40 + len(nm))))
    runs = _sparse_run(clusters) if sparse else _runs(lcn, clusters)
    body = bytearray(_align(b"\0" * mp + runs))
    struct.pack_into("<IIBBHHH", body, 0, atype, len(body), 1, len(name), 0x40 if name else 0, 0, 0)
    struct.pack_into("<QQHBB", body, 0x10, lowest_vcn, lowest_vcn + clusters - 1, mp, 0, 0)
    struct.pack_into("<QQQ", body, 0x28, clusters * CL, data_size, data_size)
    body[0x40:0x40 + len(nm)] = nm
    return bytes(body)


def _usa(buf, ofs, sectors, usn=b"\x01\x00"):
    b = bytearray(buf)
    struct.pack_into("<HH", b, 4, ofs, sectors + 1)
    b[ofs:ofs + 2] = usn
    for i in range(1, sectors + 1):
        end = i * 512
        b[ofs + 2 * i:ofs + 2 * i + 2] = b[end - 2:end]
        b[end - 2:end] = usn
    return bytes(b)


def record(num, attrs, flags=1, base=0):
    b = bytearray(REC)
    b[:4] = b"FILE"
    struct.pack_into("<HHQHHHHII", b, 4, 0x30, 3, 0, 1, 1, 0x38, flags, 0, REC)
    struct.pack_into("<Q", b, 0x20, base)
    off = 0x38
    for a in attrs:
        b[off:off + len(a)] = a
        off += len(a)
    b[off:off + 4] = b"\xff\xff\xff\xff"
    struct.pack_into("<I", b, 0x18, off + 8)
    return _usa(bytes(b), 0x30, 2)


def file_name_key(name, parent=5):
    nm = name.encode("utf-16-le")
    k = bytearray(0x42 + len(nm))
    struct.pack_into("<Q", k, 0, parent)
    k[0x40] = len(name)
    k[0x41] = 1                        # Win32 name
    k[0x42:] = nm
    return bytes(k)


def entry(name, ref, sub=None):
    key = file_name_key(name)
    flags = 1 if sub is not None else 0
    body = bytearray(_align(b"\0" * 16 + key))
    if sub is not None:
        body += b"\0" * 8
    struct.pack_into("<QHHH", body, 0, ref, len(body), len(key), flags)
    body[16:16 + len(key)] = key
    if sub is not None:
        struct.pack_into("<Q", body, len(body) - 8, sub)
    return bytes(body)


def end_entry(sub=None):
    body = bytearray(16 + (8 if sub is not None else 0))
    struct.pack_into("<QHHH", body, 0, 0, len(body), 0, 2 | (1 if sub is not None else 0))
    if sub is not None:
        struct.pack_into("<Q", body, len(body) - 8, sub)
    return bytes(body)


def index_root(entries, large, block=CL):
    ents = b"".join(entries)
    v = bytearray(32)
    struct.pack_into("<IIIB", v, 0, 0x30, 1, block, 1)
    struct.pack_into("<IIIB", v, 16, 16, 16 + len(ents), 16 + len(ents), 1 if large else 0)
    return bytes(v) + ents


def indx_block(vcn, entries):
    b = bytearray(CL)
    b[:4] = b"INDX"
    struct.pack_into("<Q", b, 16, vcn)
    ents = b"".join(entries)
    struct.pack_into("<IIIB", b, 24, 0x28, 0x28 + len(ents), CL - 24, 0)
    b[0x40:0x40 + len(ents)] = ents
    return _usa(bytes(b), 0x28, 8)


def restart_page(clean, lsn, chkd=False):
    b = bytearray(CL)
    b[:4] = b"CHKD" if chkd else b"RSTR"
    struct.pack_into("<IIHhh", b, 16, CL, CL, 0x30, 1, 1)       # page sizes, area offset, version 1.1
    struct.pack_into("<QHHHH", b, 0x30, lsn, 1, 0xFFFF, 0xFFFF if clean else 0, 0x0002 if clean else 0)
    return _usa(bytes(b), 0x1E, 8)


def build(path, hiber=None, unclean=False, dirty=False, large_index=False, attr_list=False, chkd=False,
          empty_log=False, index_block=None, sparse_index=0, boot_index=1, **_ignored):
    opts = dict(hiber=hiber, unclean=unclean, dirty=dirty, large_index=large_index, attr_list=attr_list,
                chkd=chkd, empty_log=empty_log, index_block=index_block, sparse_index=sparse_index,
                boot_index=boot_index)
    large_index = large_index or bool(sparse_index)
    block = CL if index_block is None else index_block
    img = bytearray(SIZE)
    bs = bytearray(512)
    bs[0:3] = b"\xeb\x52\x90"
    bs[3:11] = b"NTFS    "
    struct.pack_into("<HB", bs, 0x0B, 512, 8)
    struct.pack_into("<QQQ", bs, 0x28, SIZE // 512 - 1, MFT_LCN, MFT_LCN + 8)
    struct.pack_into("<bxxxb", bs, 0x40, -10, boot_index)
    bs[510:512] = b"\x55\xaa"
    img[0:512] = bs

    recs = {}
    recs[0] = record(0, [nonresident(0x80, MFT_LCN, 16, 16 * CL)])
    recs[1] = record(1, [nonresident(0x80, MFT_LCN + 8, 1, CL)])
    recs[2] = record(2, [nonresident(0x80, LOG_LCN, 4, 4 * CL)])
    vol = bytearray(12)
    struct.pack_into("<BBH", vol, 8, 3, 1, 0x0001 if dirty else 0)
    recs[3] = record(3, [resident(0x70, bytes(vol))])
    hib_ref = 40
    names = [("$MFT", 0), ("$LogFile", 2), ("$Volume", 3), ("pagefile.sys", 50), ("Windows", 51)]
    if hiber:
        names.append(("hiberfil.sys", hib_ref))
    names.sort(key=lambda x: x[0].upper())
    if large_index:
        # root: one entry pointing down to block 1, the end entry to block 0; hiberfil.sys is only in block 1
        low = [n for n in names if n[0].upper() < "PAGEFILE.SYS"]
        high = [n for n in names if n[0].upper() > "PAGEFILE.SYS"]
        root = index_root([entry("pagefile.sys", 50, sub=1), end_entry(sub=0)], True, block)
        alloc = (nonresident(0xA0, 0, sparse_index, sparse_index * CL, "$I30", sparse=True) if sparse_index else
                 nonresident(0xA0, IDX_LCN, 2, 2 * CL, "$I30"))
        recs[5] = record(5, [resident(0x90, root, "$I30"), alloc], flags=3)
        img[IDX_LCN * CL:(IDX_LCN + 1) * CL] = indx_block(0, [entry(n, r) for n, r in high] + [end_entry()])
        img[(IDX_LCN + 1) * CL:(IDX_LCN + 2) * CL] = indx_block(1, [entry(n, r) for n, r in low] + [end_entry()])
    else:
        recs[5] = record(5, [resident(0x90, index_root([entry(n, r) for n, r in names] + [end_entry()], False,
                                                       block), "$I30")], flags=3)
    if hiber:
        size = 1000 if hiber == "short" else 2 * CL
        data = nonresident(0x80, HIB_LCN, 2, size)
        if attr_list:
            al = bytearray(32)
            struct.pack_into("<IHBBQQ", al, 0, 0x80, 32, 0, 0x1A, 0, hib_ref + 1)
            recs[hib_ref] = record(hib_ref, [resident(0x20, bytes(al))])
            recs[hib_ref + 1] = record(hib_ref + 1, [data], base=hib_ref)
        else:
            recs[hib_ref] = record(hib_ref, [data])
        magic = {"HIBR": b"HIBR", "hibr": b"hibr", "wake": b"wake", "zero": b"\0\0\0\0", "short": b"HIBR",
                 "RSTR": b"RSTR"}[hiber]
        img[HIB_LCN * CL:HIB_LCN * CL + 4] = magic
    for num, r in recs.items():
        o = MFT_LCN * CL + num * REC
        img[o:o + REC] = r
    if empty_log:
        img[LOG_LCN * CL:(LOG_LCN + 4) * CL] = b"\xff" * (4 * CL)
    else:
        img[LOG_LCN * CL:(LOG_LCN + 1) * CL] = restart_page(not unclean, 100, chkd)
        img[(LOG_LCN + 1) * CL:(LOG_LCN + 2) * CL] = restart_page(not unclean, 101, chkd)
    with open(path, "wb") as f:
        f.write(img)
    with open(path + ".json", "w") as f:
        json.dump(opts, f)
    return path


def options(path):
    try:
        with open(path + ".json") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def rebuild(path, **changes):
    o = options(path)
    o.update(changes)
    return build(path, **o)
