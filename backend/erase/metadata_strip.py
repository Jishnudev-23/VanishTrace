"""Remove personal metadata from files the user selects, then check it is gone.

- JPEG: drop APP1 (EXIF, XMP), APP13 (IPTC) and COM segments. Lossless: the image data is
  copied byte for byte, never re-compressed.
- PNG: drop tEXt, iTXt, zTXt, eXIf and tIME chunks. Lossless.
- TIFF, WebP: re-saved by Pillow without EXIF (TIFF and lossless WebP keep every pixel;
  a lossy WebP is saved lossless so quality does not drop further).
- PDF: remove the document info dictionary and the XMP metadata stream.
- docx, xlsx, pptx: empty the author fields in docProps/core.xml and app.xml; every other
  part of the file is copied unchanged.

The new file is written next to the original and swapped in with an atomic replace, so a
crash never leaves a half-written file.
"""

from __future__ import annotations

import os
import struct
import tempfile
import zipfile
from pathlib import Path

from defusedxml import ElementTree

from ..recon import file_meta

JPEG_DROP = {0xE1, 0xED, 0xFE}  # APP1, APP13, COM
PNG_DROP = {b"tEXt", b"iTXt", b"zTXt", b"eXIf", b"tIME"}
OFFICE_CLEAR = {"creator", "lastModifiedBy", "Company", "Manager"}


class StripError(ValueError):
    pass


def read_personal(path: Path) -> dict:
    """The personal fields a scan would report for this file (same code as the scan)."""
    suffix = path.suffix.lower()
    if suffix in file_meta.IMAGE_SUFFIXES:
        meta = file_meta._image_meta(path)
    elif suffix == ".pdf":
        meta = file_meta._pdf_meta(path)
    elif suffix in file_meta.OFFICE_SUFFIXES:
        meta = file_meta._office_meta(path)
    else:
        raise StripError(f"Unsupported file type: {path.name}")
    return {k: v for k, v in meta.items() if k in file_meta.PERSONAL_KEYS}


# ---- JPEG / PNG (lossless) ------------------------------------------------------------------


def strip_jpeg(data: bytes) -> bytes:
    if data[:2] != b"\xff\xd8":
        raise StripError("Not a JPEG file.")
    out = bytearray(b"\xff\xd8")
    i = 2
    while i < len(data):
        if data[i] != 0xFF:
            raise StripError("Damaged JPEG: unexpected byte between segments.")
        marker = data[i + 1]
        if marker == 0xD9:  # end of image
            out += data[i:]
            break
        if marker == 0xDA:  # start of scan: the rest is image data, copy as is
            out += data[i:]
            break
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:  # markers without length
            out += data[i : i + 2]
            i += 2
            continue
        (length,) = struct.unpack(">H", data[i + 2 : i + 4])
        segment = data[i : i + 2 + length]
        if marker not in JPEG_DROP:
            out += segment
        i += 2 + length
    return bytes(out)


def strip_png(data: bytes) -> bytes:
    sig = b"\x89PNG\r\n\x1a\n"
    if not data.startswith(sig):
        raise StripError("Not a PNG file.")
    out = bytearray(sig)
    i = len(sig)
    while i < len(data):
        (length,) = struct.unpack(">I", data[i : i + 4])
        ctype = data[i + 4 : i + 8]
        chunk = data[i : i + 12 + length]
        if ctype not in PNG_DROP:
            out += chunk
        i += 12 + length
        if ctype == b"IEND":
            break
    return bytes(out)


def _resave_with_pillow(src: Path, dst: Path) -> None:
    from PIL import Image

    with Image.open(src) as img:
        img.load()
        fmt = img.format
        icc = img.info.get("icc_profile")
        clean = img.copy()  # pixels only: EXIF and TIFF tags are not carried over
    clean.info = {}
    params: dict = {}
    if icc:
        params["icc_profile"] = icc  # keep colours correct; not personal data
    if fmt == "WEBP":
        params["lossless"] = True
    clean.save(dst, format=fmt, **params)


# ---- PDF / Office -----------------------------------------------------------------------------


def _strip_pdf(src: Path, dst: Path) -> None:
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=PdfReader(src))
    writer.metadata = None
    writer.xmp_metadata = None
    with open(dst, "wb") as fh:
        writer.write(fh)


def _clean_props(xml: bytes) -> bytes:
    root = ElementTree.fromstring(xml)
    for el in root.iter():
        if el.tag.rsplit("}", 1)[-1] in OFFICE_CLEAR:
            el.text = ""
    from xml.etree.ElementTree import tostring  # noqa: S405 - serialising our own tree

    return tostring(root, xml_declaration=True, encoding="UTF-8")


def _strip_office(src: Path, dst: Path) -> None:
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename in ("docProps/core.xml", "docProps/app.xml"):
                if info.file_size > file_meta.MAX_XML_BYTES:
                    raise StripError("Document properties are too large to process.")
                data = _clean_props(data)
            zout.writestr(info, data)


# ---- entry points ----------------------------------------------------------------------------


def write_clean_copy(src: Path, dst: Path) -> None:
    suffix = src.suffix.lower()
    if suffix in {".jpg", ".jpeg"}:
        dst.write_bytes(strip_jpeg(src.read_bytes()))
    elif suffix == ".png":
        dst.write_bytes(strip_png(src.read_bytes()))
    elif suffix in {".tif", ".tiff", ".webp"}:
        _resave_with_pillow(src, dst)
    elif suffix == ".pdf":
        _strip_pdf(src, dst)
    elif suffix in file_meta.OFFICE_SUFFIXES:
        _strip_office(src, dst)
    else:
        raise StripError(f"Unsupported file type: {src.name}")


def strip_in_place(path: Path) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=".vt-clean-", suffix=path.suffix, dir=path.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        write_clean_copy(path, tmp)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
