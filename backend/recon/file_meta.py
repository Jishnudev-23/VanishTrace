"""Metadata found in files the user selects. Self mode only. Files are opened read-only.

- Images (JPEG, TIFF, PNG, WebP): EXIF author, camera, serial numbers, dates, software,
  and whether GPS data is present. GPS coordinates are never read out or stored.
- PDF: document info (Author, Creator, Producer, Title).
- Office (docx, xlsx, pptx): docProps core.xml and app.xml (creator, last modified by, company).
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from defusedxml import ElementTree

from ..paths import UnsafePath, check_file
from .base import FindingDraft, Plugin, ScanContext, SourceError, clean_text

MAX_FILE_BYTES = 200 * 1024**2
MAX_FILES = 500
MAX_XML_BYTES = 1024**2

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".tif", ".tiff", ".png", ".webp"}
OFFICE_SUFFIXES = {".docx", ".xlsx", ".pptx"}
ALL_SUFFIXES = IMAGE_SUFFIXES | OFFICE_SUFFIXES | {".pdf"}

# EXIF tag ids -> labels. Only fields that identify a person or a device.
EXIF_FIELDS = {
    0x013B: "artist",
    0x8298: "copyright",
    0x010F: "camera_make",
    0x0110: "camera_model",
    0x0131: "software",
    0x0132: "modified",
    0x9C9D: "xp_author",
}
EXIF_IFD_FIELDS = {
    0xA431: "camera_serial",
    0xA435: "lens_serial",
    0x9003: "taken",
    0xA430: "camera_owner",
}
PERSONAL_KEYS = {
    "artist",
    "copyright",
    "xp_author",
    "camera_serial",
    "lens_serial",
    "camera_owner",
    "author",
    "creator",
    "last_modified_by",
    "company",
    "gps",
}


def _image_meta(path: Path) -> dict:
    from PIL import Image

    meta: dict = {}
    with Image.open(path) as img:
        exif = img.getexif()
        for tag, label in EXIF_FIELDS.items():
            if tag in exif:
                value = exif[tag]
                if isinstance(value, bytes):
                    value = value.decode(
                        "utf-16-le" if label == "xp_author" else "utf-8", "ignore"
                    ).rstrip("\x00")
                meta[label] = clean_text(value, 120)
        sub = exif.get_ifd(0x8769)
        for tag, label in EXIF_IFD_FIELDS.items():
            if tag in sub:
                meta[label] = clean_text(sub[tag], 120)
        if exif.get_ifd(0x8825):
            meta["gps"] = "present (coordinates not shown)"
    return {k: v for k, v in meta.items() if v}


def _pdf_meta(path: Path) -> dict:
    from pypdf import PdfReader

    info = PdfReader(path).metadata or {}
    mapping = {
        "/Author": "author",
        "/Creator": "creator",
        "/Producer": "producer",
        "/Title": "title",
    }
    return {
        label: clean_text(info.get(key), 120) for key, label in mapping.items() if info.get(key)
    }


def _office_meta(path: Path) -> dict:
    meta: dict = {}
    wanted = {
        "creator": "author",
        "lastModifiedBy": "last_modified_by",
        "Company": "company",
        "created": "created",
        "Application": "application",
    }
    with zipfile.ZipFile(path) as zf:
        for part in ("docProps/core.xml", "docProps/app.xml"):
            try:
                info = zf.getinfo(part)
            except KeyError:
                continue
            if info.file_size > MAX_XML_BYTES:
                continue
            root = ElementTree.fromstring(zf.read(part))
            for el in root.iter():
                local = el.tag.rsplit("}", 1)[-1]
                if local in wanted and el.text and el.text.strip():
                    meta[wanted[local]] = clean_text(el.text, 120)
    return meta


class FileMetaPlugin(Plugin):
    name = "file_meta"
    label = "Metadata in selected files"
    modes = ("self",)

    def should_run(self, ctx: ScanContext) -> bool:
        return ctx.mode == "self" and bool(ctx.inputs.file_paths)

    def run(self, ctx: ScanContext) -> list[FindingDraft]:
        if len(ctx.inputs.file_paths) > MAX_FILES:
            raise SourceError(f"At most {MAX_FILES} files per scan.")
        findings = []
        problems = []
        for raw in ctx.inputs.file_paths:
            try:
                path = check_file(raw, ALL_SUFFIXES, MAX_FILE_BYTES)
            except UnsafePath as exc:
                problems.append(str(exc))
                continue
            suffix = path.suffix.lower()
            try:
                if suffix in IMAGE_SUFFIXES:
                    meta = _image_meta(path)
                elif suffix == ".pdf":
                    meta = _pdf_meta(path)
                else:
                    meta = _office_meta(path)
            except Exception as exc:  # noqa: BLE001 - a damaged file must not stop the scan
                problems.append(f"Could not read {path.name}: {type(exc).__name__}")
                continue
            personal = sorted(k for k in meta if k in PERSONAL_KEYS)
            if not personal:
                continue
            findings.append(
                FindingDraft(
                    source=self.name,
                    type="file_metadata",
                    value=f"{path.name}: {', '.join(personal)}",
                    confidence=1.0,
                    detail={"path": str(path), "fields": meta},
                )
            )
        if problems and not findings:
            raise SourceError("; ".join(problems[:5]))
        if problems:
            findings.append(
                FindingDraft(
                    source=self.name,
                    type="note",
                    value="Some files were skipped",
                    confidence=1.0,
                    detail={"skipped": problems[:50]},
                )
            )
        return findings
