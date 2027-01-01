"""Search for planted markers after erasing: in a folder (what a normal user can still see)
or in a raw disk image (what a forensic tool can recover, including deleted space).

Markers are searched as ASCII/UTF-8 and as UTF-16LE. Images are read in chunks with an
overlap, so a marker split across two chunks is still found. The output JSON can be imported
into VanishTrace (Report > Forensic results).

    python -m tools.forensic.search_markers --manifest m.json --folder <path> --out r.json
    python -m tools.forensic.search_markers --manifest m.json --image disk.raw --out r.json

A raw image is a byte-for-byte copy (.raw, .dd, .img). Convert VM disks first, for example
`qemu-img convert -O raw disk.vhdx disk.raw`. Reading a live drive needs admin rights and is
not supported here on purpose: work on an image, inside the test VM setup.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

TOOL = "vanishtrace-search-markers"
VERSION = "1.0"
CHUNK = 8 * 1024 * 1024
MAX_HITS_PER_MARKER = 50


def _patterns(marker: str) -> dict[str, bytes]:
    return {"utf8": marker.encode("utf-8"), "utf16le": marker.encode("utf-16-le")}


def _find_all(
    data: bytes, needle: bytes, base: int, hits: list, encoding: str, limit_from: int = 0
) -> None:
    start = 0
    while len(hits) < MAX_HITS_PER_MARKER:
        i = data.find(needle, start)
        if i < 0:
            return
        if i + len(needle) > limit_from:  # skip matches wholly inside the overlap seen before
            hits.append({"offset": base + i, "encoding": encoding})
        start = i + 1


def search_stream(stream, markers: list[str]) -> tuple[dict[str, list], str, int]:
    """Search a binary stream. Returns (hits per marker, sha256 of the stream, size)."""
    patterns = {m: _patterns(m) for m in markers}
    overlap = max((len(p) for ps in patterns.values() for p in ps.values()), default=1) - 1
    hits: dict[str, list] = {m: [] for m in markers}
    digest = hashlib.sha256()
    tail = b""
    offset = 0
    while True:
        chunk = stream.read(CHUNK)
        if not chunk:
            break
        digest.update(chunk)
        data = tail + chunk
        base = offset - len(tail)
        for m, ps in patterns.items():
            for enc, needle in ps.items():
                _find_all(data, needle, base, hits[m], enc, limit_from=len(tail))
        offset += len(chunk)
        tail = data[-overlap:] if overlap else b""
    return hits, digest.hexdigest(), offset


def search_image(image: Path, markers: list[str]) -> dict:
    with open(image, "rb") as fh:
        hits, sha, size = search_stream(fh, markers)
    return {
        "method": "raw image",
        "target": str(image),
        "target_sha256": sha,
        "target_bytes": size,
        "hits": hits,
    }


def search_folder(folder: Path, markers: list[str]) -> dict:
    from backend.erase.local_fs import walk  # link-safe walk, never enters junctions

    hits: dict[str, list] = {m: [] for m in markers}
    files = 0
    for kind, path in walk(folder):
        if kind != "file":
            continue
        files += 1
        name_hits = [m for m in markers if m in path.name]
        for m in name_hits:
            hits[m].append({"file": str(path), "encoding": "file name"})
        try:
            with open(path, "rb") as fh:
                found, _, _ = search_stream(fh, markers)
        except OSError:
            continue
        for m, h in found.items():
            for hit in h:
                hits[m].append({"file": str(path), **hit})
    return {
        "method": "live folder",
        "target": str(folder),
        "target_sha256": None,
        "files_searched": files,
        "hits": hits,
    }


def run(manifest_path: Path, folder: Path | None, image: Path | None) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    ids = [m["id"] for m in manifest["markers"]]
    if image is not None:
        result = search_image(image, ids)
    elif folder is not None:
        result = search_folder(folder, ids)
    else:
        raise SystemExit("Give --folder or --image.")
    markers = []
    for m in manifest["markers"]:
        h = result["hits"][m["id"]]
        markers.append(
            {
                "id": m["id"],
                "label": m["label"],
                "erase_with": m["erase_with"],
                "found": bool(h),
                "hits": h[:MAX_HITS_PER_MARKER],
            }
        )
    return {
        "tool": TOOL,
        "version": VERSION,
        "searched_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "method": result["method"],
        "target": result["target"],
        "target_sha256": result["target_sha256"],
        "markers": markers,
        "found": sum(1 for m in markers if m["found"]),
        "total": len(markers),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--manifest", required=True, type=Path)
    ap.add_argument("--folder", type=Path)
    ap.add_argument("--image", type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args(argv)
    result = run(args.manifest, args.folder, args.image)
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(
        f"{result['found']} of {result['total']} markers found ({result['method']}). "
        f"Results: {args.out}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
