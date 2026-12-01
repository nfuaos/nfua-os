"""Packets: one JSON object per line ({"id", "type", "body"} plus an optional payload declaration).

Parsing is strict about shape and lenient where real phones differ (an "id" sent as a string).
Nothing here does I/O.
"""
import json
import time

from . import names


class BadPacket(ValueError):
    pass


class Packet:
    __slots__ = ("type", "body", "id", "payload_size", "transfer")

    def __init__(self, type, body=None, id=None, payload_size=None, transfer=None):
        self.type = type
        self.body = dict(body or {})
        self.id = int(time.time() * 1000) if id is None else id
        self.payload_size = payload_size        # None = no payload
        self.transfer = transfer                # {"port": N} when a payload is offered

    def __repr__(self):
        return "Packet(%s, %d body keys%s)" % (self.type, len(self.body),
                                               ", payload %s" % self.payload_size if self.has_payload() else "")

    def has_payload(self):
        return self.payload_size is not None and self.transfer is not None

    # ---- typed reads of the body (a wrong type counts as missing) ----
    def get_str(self, key, default=None):
        v = self.body.get(key)
        return v if isinstance(v, str) else default

    def get_int(self, key, default=None):
        v = self.body.get(key)
        if isinstance(v, bool):
            return default
        if isinstance(v, int):
            return v
        if isinstance(v, str) and v.strip().lstrip("-").isdigit() and len(v) < 20:
            return int(v)
        return default

    def get_bool(self, key, default=None):
        v = self.body.get(key)
        return v if isinstance(v, bool) else default

    def get_list(self, key, default=None):
        v = self.body.get(key)
        if isinstance(v, list) and all(isinstance(x, str) for x in v):
            return list(v)
        return default

    # ---- wire form ----
    def to_dict(self):
        d = {"id": self.id, "type": self.type, "body": self.body}
        if self.has_payload():
            d["payloadSize"] = self.payload_size
            d["payloadTransferInfo"] = self.transfer
        return d

    def to_bytes(self):
        # json.dumps escapes every control character, so the line holds no raw newline.
        return (json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")

    @classmethod
    def parse(cls, line, limit=names.MAX_LINE):
        if isinstance(line, (bytes, bytearray)):
            if len(line) > limit:
                raise BadPacket("too long")
            try:
                line = bytes(line).decode("utf-8")
            except UnicodeDecodeError:
                raise BadPacket("not UTF-8")
        elif len(line) > limit:
            raise BadPacket("too long")
        try:
            d = json.loads(line)
        except (ValueError, RecursionError):
            raise BadPacket("not JSON")
        if not isinstance(d, dict):
            raise BadPacket("not an object")
        t = d.get("type")
        if not isinstance(t, str) or not names.TYPE_RE.match(t):
            raise BadPacket("bad type")
        body = d.get("body", {})
        if not isinstance(body, dict):
            raise BadPacket("bad body")
        pid = d.get("id", 0)
        if isinstance(pid, str):
            pid = int(pid) if pid.strip().isdigit() and len(pid) < 20 else 0
        elif isinstance(pid, bool) or not isinstance(pid, int):
            pid = 0
        size = d.get("payloadSize")
        info = d.get("payloadTransferInfo")
        if size is None:
            size = info = None
        else:
            if isinstance(size, bool) or not isinstance(size, int) or size < 0 or size > names.MAX_PAYLOAD:
                raise BadPacket("bad payload size")
            if not isinstance(info, dict):
                raise BadPacket("payload without transfer info")
            port = info.get("port")
            if isinstance(port, bool) or not isinstance(port, int) or \
                    not names.TCP_MIN <= port <= names.PAYLOAD_MAX:
                raise BadPacket("bad payload port")
            info = {"port": port}
        return cls(t, body, pid, size, info)


class LineBuffer:
    """Splits a byte stream into lines.

    strict=True (identity before TLS): a line longer than `limit` raises BadPacket.
    strict=False (a paired link): an over-long line is dropped whole and counted in `dropped`;
    the link stays up, as the phone app does.
    """

    def __init__(self, limit, strict=False):
        self.limit = limit
        self.strict = strict
        self.buf = bytearray()
        self.discarding = False
        self.dropped = 0

    def feed(self, data):
        out = []
        start = 0
        while True:
            nl = data.find(b"\n", start)
            if nl < 0:
                rest = data[start:]
                if self.discarding:
                    return out
                if len(self.buf) + len(rest) > self.limit:
                    if self.strict:
                        raise BadPacket("line too long")
                    self.buf.clear()
                    self.discarding = True
                    self.dropped += 1
                    return out
                self.buf += rest
                return out
            piece = data[start:nl]
            if self.discarding:
                self.discarding = False
            elif len(self.buf) + len(piece) > self.limit:
                if self.strict:
                    raise BadPacket("line too long")
                self.dropped += 1
                self.buf.clear()
            else:
                self.buf += piece
                line = bytes(self.buf).strip()
                self.buf.clear()
                if line:
                    out.append(line)
            start = nl + 1

    def pending(self):
        return len(self.buf)
