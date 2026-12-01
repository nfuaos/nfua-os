"""Turn what is on the clipboard into a history item, and an item back into clipboard data.

Kept formats (raw bytes as the owner offered them):
    text/plain (UTF-8), text/html, text/uri-list, x-special/gnome-copied-files,
    application/x-kde-cutselection, text/x-moz-url and one picture format (png preferred).
Skipped: anything marked x-kde-passwordManagerHint = secret (password managers).
"""

import hashlib
from urllib.parse import unquote, urlparse

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, Qt
from PyQt6.QtGui import QImage

from store import Item

TEXT_CAP = 16 << 20          # per text format
IMAGE_CAP = 32 << 20         # encoded picture
ITEM_CAP = 64 << 20          # everything of one item
PREVIEW_CHARS = 4000
THUMB_W, THUMB_H = 640, 240  # device pixels (the card shows it at half size on 200 %)

SECRET_HINT = "x-kde-passwordManagerHint"
SECRET_HINTS = (SECRET_HINT, "application/x-kde-passwordManagerHint")
EXTRA = ("text/html", "text/uri-list", "x-special/gnome-copied-files",
         "application/x-kde-cutselection", "text/x-moz-url")
IMAGE_TYPES = ("image/png", "image/jpeg", "image/bmp", "image/gif", "image/webp", "image/tiff")


class Skip(Exception):
    """The clipboard content is not recorded (secret, empty, too big)."""


def is_secret(md):
    formats = set(md.formats())
    for fmt in SECRET_HINTS:
        if fmt in formats and bytes(md.data(fmt)).strip(b" \t\r\n\x0b\x0c\x00").lower() == b"secret":
            return True
    return False


def file_urls(uri_list):
    """Local paths of a text/uri-list, or None when it is not purely a list of local files."""
    paths = []
    for line in uri_list.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        u = urlparse(line)
        if u.scheme != "file":
            return None
        paths.append(unquote(u.path))
    return paths or None


def _thumb(img):
    t = img
    if img.width() > THUMB_W or img.height() > THUMB_H:
        t = img.scaled(THUMB_W, THUMB_H, Qt.AspectRatioMode.KeepAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
    t = t.convertToFormat(QImage.Format.Format_ARGB32)
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    t.save(buf, "PNG", 1)               # fast compression; it is small anyway
    ptr = t.constBits()
    ptr.setsize(t.sizeInBytes())
    return bytes(ba), hashlib.sha1(bytes(ptr)).hexdigest()


MISSED = []        # formats an owner advertised but returned empty (diagnostics)


def capture(md):
    """(Item, {mime: bytes}, thumb png or None, picture bytes still to decode or None)
    for a QMimeData, or raise Skip.  When the last value is set, finish_image() completes
    the item (in a worker thread) before it is stored."""
    if md is None:
        raise Skip("no data")
    fmts = md.formats()
    if is_secret(md):
        raise Skip("secret")
    payload = {}
    total = 0

    def take(mime, data, cap):
        nonlocal total
        if not data or len(data) > cap or total + len(data) > ITEM_CAP:
            return False
        payload[mime] = data
        total += len(data)
        return True

    text = md.text() if md.hasText() else ""
    if text:
        raw = text.encode("utf-8", "surrogatepass")
        if len(raw) > TEXT_CAP:
            raise Skip(f"text too big ({len(raw)} bytes)")
        take("text/plain", raw, TEXT_CAP)
    for mime in EXTRA:
        if mime in fmts:
            data = bytes(md.data(mime))
            if not data:                 # advertised but not delivered (owner busy): ask once more
                data = bytes(md.data(mime))
                if not data:
                    MISSED.append(mime)
            take(mime, data, TEXT_CAP)

    files = file_urls(payload["text/uri-list"]) if "text/uri-list" in payload else None
    cut = (payload.get("application/x-kde-cutselection", b"").strip() == b"1" or
           payload.get("x-special/gnome-copied-files", b"").startswith(b"cut"))

    thumb = None
    item = Item()
    if files:
        item.kind = "files"
        item.files = files[:500]
        item.cut = cut
        item.preview = "\n".join(p.rsplit("/", 1)[-1] or p for p in files[:200])
        key_src = b"files" + payload["text/uri-list"] + (b"cut" if cut else b"")
    elif text.strip():
        item.kind = "text"
        item.preview = text[:PREVIEW_CHARS]
        key_src = b"text" + payload["text/plain"]
    else:
        item.kind = "image"
        key_src = None
    img = None
    # a picture is kept for picture items, and next to text only when it is small
    img_mime = next((m for m in IMAGE_TYPES if m in fmts), None)
    if img_mime is None and md.hasImage():
        img_mime = "application/x-qt-image"
    if img_mime and item.kind in ("image", "text"):
        if img_mime == "application/x-qt-image":
            img = md.imageData()
            img = img if isinstance(img, QImage) else QImage()
            data = b""
            if not img.isNull():
                ba = QByteArray()
                buf = QBuffer(ba)
                buf.open(QIODevice.OpenModeFlag.WriteOnly)
                img.save(buf, "PNG")
                data, img_mime = bytes(ba), "image/png"
        else:
            data = bytes(md.data(img_mime))
            img = None                            # not decoded on the GUI thread
        if item.kind == "image":
            if not data or (img is not None and img.isNull()):
                raise Skip("nothing usable")
            if len(data) > IMAGE_CAP or total + len(data) > ITEM_CAP:
                raise Skip(f"picture too big ({len(data)} bytes)")
            take(img_mime, data, IMAGE_CAP)
            if img is None:                       # decoded later, off the GUI thread
                item.key = ""
                return item, payload, None, data
            thumb = finish_image(item, img)
            return item, payload, thumb, None
        elif data and len(data) <= (4 << 20):
            take(img_mime, data, IMAGE_CAP)
    if not payload or key_src is None:
        raise Skip("empty")
    item.key = hashlib.sha1(key_src).hexdigest()
    return item, payload, thumb, None


def finish_image(item, img):
    """Size, preview, identity and thumbnail of a picture item (safe in a worker thread).
    Returns the thumbnail PNG.  The identity is the thumbnail's pixels, so the same picture
    copied again (even re-encoded by another app) is recognised."""
    if isinstance(img, (bytes, bytearray)):
        img = QImage.fromData(img)
    if img.isNull():
        raise Skip("picture cannot be decoded")
    thumb, pix_hash = _thumb(img)
    item.w, item.h = img.width(), img.height()
    item.preview = f"{img.width()} x {img.height()}"
    item.key = hashlib.sha1(b"image" + pix_hash.encode()).hexdigest()
    return thumb


class ItemMime(QMimeData):
    """Clipboard data for pasting an item.  Pictures are offered in their stored format and,
    decoded only when someone asks for another one, in every format Qt can convert to."""

    def __init__(self, payload):
        super().__init__()
        self._payload = payload
        self._image = None
        self._img_mime = next((m for m in payload if m.startswith("image/")), None)
        for mime, data in payload.items():
            if mime == "text/plain":
                self.setText(data.decode("utf-8", "surrogatepass"))
                self.setData("text/plain;charset=utf-8", data)
            else:
                self.setData(mime, data)

    def formats(self):
        f = super().formats()
        if self._img_mime and "application/x-qt-image" not in f:
            f.append("application/x-qt-image")
        return f

    def hasFormat(self, mime):
        return mime in self.formats()

    def retrieveData(self, mime, type_):
        if mime == "application/x-qt-image" and self._img_mime:
            if self._image is None:
                self._image = QImage.fromData(self._payload[self._img_mime])
            return self._image
        return super().retrieveData(mime, type_)
