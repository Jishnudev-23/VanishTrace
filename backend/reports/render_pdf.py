"""PDF rendering of a report snapshot with reportlab, simple or technical.

Same sections and the same counts box and "F12 ... status" wording as the HTML version.
reportlab Paragraphs interpret a small markup language, so every value is XML-escaped.
Fonts: the built-in Helvetica covers Western European text; other scripts may not display.
"""

from __future__ import annotations

import io
from xml.sax.saxutils import escape as xml_escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    ListFlowable,
    ListItem,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .common import SECTIONS, consent_text, counts_lines, fmt_dt, n, plain_summary, recovery_lines

STYLES = getSampleStyleSheet()
BODY = ParagraphStyle("vt-body", parent=STYLES["BodyText"], fontSize=9.5, leading=12.5)
SMALL = ParagraphStyle(
    "vt-small", parent=BODY, fontSize=8, leading=10, textColor=colors.HexColor("#5d6673")
)
H1 = ParagraphStyle("vt-h1", parent=STYLES["Heading1"], fontSize=16, spaceAfter=2)
H2 = ParagraphStyle("vt-h2", parent=STYLES["Heading2"], fontSize=12, spaceBefore=10, spaceAfter=4)
H3 = ParagraphStyle("vt-h3", parent=STYLES["Heading3"], fontSize=10, spaceBefore=6, spaceAfter=2)
CELL = ParagraphStyle("vt-cell", parent=BODY, fontSize=8, leading=10)
GRID = TableStyle(
    [
        ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#d8dce2")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f4f5f7")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]
)


ASCII_PUNCT = str.maketrans(
    {
        "\u2014": "-",
        "\u2013": "-",
        "\u00b7": "-",
        "\u2026": "...",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
    }
)


def _e(value) -> str:
    # Plain punctuation: the built-in PDF fonts do not show every Unicode dash or dot.
    return xml_escape(("" if value is None else str(value)).translate(ASCII_PUNCT))


def _p(text, style=BODY) -> Paragraph:
    return Paragraph(_e(text), style)


def _table(header: list[str], rows: list[list], widths: list[float]) -> Table:
    data = [[Paragraph(f"<b>{_e(h)}</b>", CELL) for h in header]]
    data += [[Paragraph(_e(c), CELL) for c in row] for row in rows]
    t = Table(data, colWidths=[w * mm for w in widths], repeatRows=1)
    t.setStyle(GRID)
    return t


def _bullets(items: list[str], numbered: bool = False) -> ListFlowable:
    return ListFlowable(
        [ListItem(_p(x)) for x in items], bulletType="1" if numbered else "bullet", leftIndent=12
    )


def _counts(snap: dict) -> Table:
    t = Table(
        [[Paragraph("<b>Counts</b>", BODY)], *[[_p(line)] for line in counts_lines(snap)]],
        colWidths=[180 * mm],
    )
    t.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#d8dce2")),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fafbfc")),
            ]
        )
    )
    return t


def _line(f: dict) -> str:
    return f"{f['ref']} · {f['status_word']} · {f['label']}: {f['value']}" + (
        " · came back after erasure" if f["returned"] else ""
    )


def _simple(name: str, snap: dict) -> list:
    fs = snap["findings"]
    if name == "summary":
        return [Paragraph("Summary", H2), _p(plain_summary(snap))]
    if name == "findings":
        out = [Paragraph("Findings", H2)]
        for level, title in (
            ("high", "High risk"),
            ("medium", "Medium risk"),
            ("low", "Low risk"),
            (None, "Not scored"),
        ):
            group = [f for f in fs if f["level"] == level]
            if group:
                out += [
                    Paragraph(_e(title), H3),
                    _p(group[0]["why"], SMALL),
                    _bullets([_line(f) for f in group]),
                ]
        if not fs:
            out.append(_p("Nothing was found by the sources VanishTrace checked."))
        return out
    if name == "erase":
        out = [Paragraph("Erase results", H2)]
        for status in ("erased", "pending", "refused", "cannot_remove"):
            group = [f for f in fs if f["status"] == status]
            word = status.replace("_", " ")
            out.append(Paragraph(_e(f"{word.capitalize()} ({len(group)})"), H3))
            out.append(_bullets([_line(f) for f in group]) if group else _p("None.", SMALL))
        jobs = snap["erase"]["jobs"]
        if jobs:
            out.append(
                _p(
                    f"On this computer: {n(sum(j['changed'] for j in jobs), 'file', 'files')} "
                    f"deleted or cleaned in {n(len(jobs), 'erase run', 'erase runs')}."
                )
            )
        return out
    if name == "forensics":
        return [Paragraph("What could still be recovered", H2), _bullets(recovery_lines(snap))]
    if name == "next":
        return [Paragraph("Next steps", H2), _bullets(snap["next_steps"]["simple"], True)]
    return []


def _technical(name: str, snap: dict) -> list:
    fs, case = snap["findings"], snap["case"]
    if name == "summary":
        c = case["consent"]
        rows = [
            ["Report", f"{snap['kind']} report, generated {fmt_dt(snap['generated_at'])}"],
            ["Case", f"scan {case['scan_id']} ({case['mode']})"],
            ["Scope", f"email {case['email']}; usernames {', '.join(case['usernames']) or 'none'}"],
            [
                "Scan times",
                f"started {fmt_dt(case['created_at'])}, finished {fmt_dt(case['finished_at'])}",
            ],
            [
                "Re-scans",
                ", ".join(f"#{r['id']} {fmt_dt(r['created_at'])}" for r in case["rescans"])
                or "none",
            ],
            ["Consent", consent_text(c)],
            ["Mock findings left out", case["mock_left_out"]],
            ["Tool versions", ", ".join(f"{k} {v}" for k, v in snap["tool_versions"].items())],
        ]
        return [Paragraph("Summary", H2), _table(["Item", "Value"], rows, [40, 140])]
    if name == "findings":
        rows = [
            [
                f["ref"],
                f["status_word"],
                f["source"],
                f["value"],
                f"{f['confidence']:.2f}",
                f"{f['risk']} {f['level'] or ''}",
                "; ".join(f"{r['factor']} {r['points']}: {r['reason']}" for r in f["reasons"]),
            ]
            for f in fs
        ]
        return [
            Paragraph("Findings", H2),
            _table(
                ["Ref", "Status", "Source", "Value (masked)", "Conf.", "Risk", "Scoring factors"],
                rows,
                [12, 20, 16, 36, 11, 18, 67],
            ),
        ]
    if name == "erase":
        rows = []
        for f in fs:
            a = f["action"] or {}
            rows.append(
                [
                    f["ref"],
                    f["status_word"],
                    a.get("method", "—"),
                    fmt_dt(a.get("verified_at")),
                    ", ".join(f"{k}={v}" for k, v in (a.get("evidence") or {}).items()),
                ]
            )
        jobs = [
            [
                f"#{j['job_id']}",
                j["kind"],
                j["status"],
                j["changed"],
                j["failed"],
                j["remaining"],
                fmt_dt(j["run_at"]),
            ]
            for j in snap["erase"]["jobs"]
        ]
        reqs = [
            [
                r["organisation"],
                r["law"].upper(),
                r["status"].replace("_", " "),
                r["sent_at"] or "—",
                r["due_at"] or "—",
            ]
            for r in snap["erase"]["requests"]
        ]
        return [
            Paragraph("Erase results", H2),
            _table(["Ref", "Status", "Method", "Verified", "Evidence"], rows, [12, 20, 35, 28, 85]),
            Paragraph("Erase runs on this computer", H3),
            _table(
                ["Job", "What", "Status", "Changed", "Failed", "Left", "When"],
                jobs,
                [14, 34, 22, 20, 18, 16, 56],
            ),
            Paragraph("Erasure requests", H3),
            _table(
                ["Organisation", "Law", "Status", "Sent", "Reply due"], reqs, [60, 20, 30, 35, 35]
            ),
        ]
    if name == "forensics":
        runs = snap["forensics"]
        if not runs:
            return [
                Paragraph("Forensics", H2),
                _p(
                    "No forensic test imported. Method: docs/forensic-test.md (test VM, "
                    "planted markers, raw image search, Autopsy)."
                ),
            ]
        out = [Paragraph("Forensics", H2)]
        for r in runs:
            out.append(
                _p(
                    f"Run #{r['id']} ({r['method']}, {fmt_dt(r['created_at'])}): "
                    f"{r['found']} of {r['total']} markers found. Target SHA-256: "
                    f"{r['target_sha256'] or 'n/a (folder search)'}"
                )
            )
            out.append(
                _table(
                    ["Marker", "Erased with", "Result"],
                    [
                        [
                            m["label"],
                            m["erase_with"],
                            f"found ({m['hits']} hits)" if m["found"] else "not found",
                        ]
                        for m in r["markers"]
                    ],
                    [50, 90, 40],
                )
            )
        return out
    if name == "next":
        return [Paragraph("Next steps", H2), _bullets(snap["next_steps"]["technical"])]
    return []


def render(snap: dict, version: str) -> bytes:
    if version not in ("simple", "technical"):
        raise ValueError("version must be simple or technical")
    section = _simple if version == "simple" else _technical
    buf = io.BytesIO()
    title = f"VanishTrace {snap['kind']} report ({version})"
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title=title,
        author="VanishTrace",
        subject="Contains personal data",
    )
    story = [
        Paragraph(_e(title), H1),
        _p(
            f"Generated {fmt_dt(snap['generated_at'])} for case {snap['case']['scan_id']}. "
            "Contains personal data: keep it private.",
            SMALL,
        ),
        Spacer(1, 4 * mm),
        KeepTogether([_counts(snap)]),
    ]
    if snap.get("explanation_ai"):
        story += [
            Paragraph("Explanation", H2),
            _p(snap["explanation_ai"]),
            _p(
                "Written by the local assistant. All numbers and statuses in this report "
                "come from VanishTrace's records, not from the assistant.",
                SMALL,
            ),
        ]
    for name in SECTIONS[snap["kind"]]:
        if name == "forensics" and snap["kind"] == "trace" and not snap["forensics"]:
            continue
        story += section(name, snap)
    story += [Paragraph("Limits", H2), _bullets(snap["limits"])]
    doc.build(story)
    return buf.getvalue()
