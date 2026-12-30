"""Validate complete provider artwork without judging its artistic content."""

def read_complete(response, limit):
    """Bound downloads and reject a short declared HTTP response body."""
    data = response.read(limit + 1)
    if not 0 < len(data) <= limit:
        return b""
    headers = getattr(response, "headers", None)
    if headers is not None:
        declared = headers.get("Content-Length")
        if isinstance(declared, str):
            if not declared.isascii() or not declared.isdecimal():
                return b""
            if int(declared) != len(data):
                return b""
    return data


def complete_image(data, max_width=4096, max_height=4096):
    """Require a complete container and successful bounded Qt decoding.

    Qt can return a non-null JPEG even if its entropy stream ends early.
    Reject incomplete containers rather than altering valid dark artwork.
    """
    if data.startswith(b"\xff\xd8"):
        if not data.endswith(b"\xff\xd9"):
            return False
    elif data.startswith(b"\x89PNG\r\n\x1a\n"):
        if not data.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82"):
            return False
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        if int.from_bytes(data[4:8], "little") + 8 != len(data):
            return False
    else:
        return False

    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImageReader
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QIODevice.ReadOnly)
    reader = QImageReader(buf)
    size = reader.size()
    return (bytes(reader.format()).lower() in (b"png", b"jpg", b"jpeg", b"webp")
            and 0 < size.width() <= max_width and 0 < size.height() <= max_height
            and not reader.read().isNull())


def complete_file(path, limit):
    """Used only in a metadata refresh, never in per-card UI projection."""
    try:
        with path.open("rb") as source:
            data = source.read(limit + 1)
        return 0 < len(data) <= limit and complete_image(data)
    except OSError:
        return False
