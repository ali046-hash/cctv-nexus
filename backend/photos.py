"""Photo handling.

* Uploads are copied to disk in chunks (memory stays flat) and checked by their file signature,
  not only by the file name.
* The original file is written once and never changed. Thumbnails and PDF copies are separate
  files or in-memory copies made FROM the original, which is only read.
* PDF/e-mail copies are kept in a cache with a byte budget, so memory use stays bounded.
"""
import hashlib
import io
from collections import OrderedDict
from pathlib import Path

from PIL import Image, ImageOps

# Refuse decompression bombs (Pillow only warns at its default limit)
Image.MAX_IMAGE_PIXELS = 60_000_000

CHUNK = 1024 * 1024
THUMB_PX = 360
PDF_PX = 1000
HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}


def sniff(head: bytes) -> bool:
    """True when the first bytes match a supported image format."""
    if head.startswith(b"\xff\xd8\xff"):
        return True  # JPEG
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return True  # PNG
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return True  # GIF
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return True  # WebP
    if head.startswith(b"BM"):
        return True  # BMP
    if len(head) >= 12 and head[4:8] == b"ftyp" and head[8:12] in HEIF_BRANDS:
        return True  # HEIC / HEIF (stored as-is; no thumbnail without a decoder)
    return False


def stream_to_file(src, dst: Path, max_bytes: int):
    """Copies an upload to `dst` in chunks. Returns (size, sha256, first 16 bytes).
    Raises ValueError when the file is larger than max_bytes (the partial file is removed)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    head = b""
    try:
        with open(dst, "wb") as out:
            while True:
                chunk = src.read(CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise ValueError("too large")
                if len(head) < 16:
                    head = (head + chunk)[:16]
                digest.update(chunk)
                out.write(chunk)
    except Exception:
        dst.unlink(missing_ok=True)
        raise
    return size, digest.hexdigest(), head


def _open_oriented(source):
    im = Image.open(source)
    return ImageOps.exif_transpose(im)


def make_thumb(path: Path, max_px: int = THUMB_PX):
    """JPEG thumbnail read FROM the original file. None when the format cannot be decoded."""
    try:
        with _open_oriented(path) as im:
            im.thumbnail((max_px, max_px))
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            out = io.BytesIO()
            im.save(out, "JPEG", quality=78, optimize=True)
            return out.getvalue()
    except Exception:
        return None


def pdf_jpeg(data: bytes, max_px: int = PDF_PX) -> bytes:
    """Smaller JPEG copy of the image bytes for PDF/e-mail. Returns the input when it cannot be decoded."""
    try:
        with _open_oriented(io.BytesIO(data)) as im:
            im.thumbnail((max_px, max_px))
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            out = io.BytesIO()
            im.save(out, "JPEG", quality=80, optimize=True)
            return out.getvalue()
    except Exception:
        return data


class ByteCache:
    """Least-recently-used cache limited by the total size of its values (bytes)."""

    def __init__(self, max_bytes: int):
        self.max_bytes = max_bytes
        self.used = 0
        self._items: OrderedDict = OrderedDict()

    def get(self, key):
        value = self._items.get(key)
        if value is not None:
            self._items.move_to_end(key)
        return value

    def put(self, key, value):
        size = len(value[1]) if isinstance(value, tuple) else len(value)
        if size > self.max_bytes:
            return
        if key in self._items:
            self._drop(key)
        self._items[key] = value
        self.used += size
        while self.used > self.max_bytes and self._items:
            oldest = next(iter(self._items))
            self._drop(oldest)

    def _drop(self, key):
        value = self._items.pop(key)
        self.used -= len(value[1]) if isinstance(value, tuple) else len(value)

    def __len__(self):
        return len(self._items)
