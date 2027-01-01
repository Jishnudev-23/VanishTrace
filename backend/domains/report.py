"""Domain exposure report, HTML and PDF. Organisation-level only: it shows the stored details,
which were masked before they were stored, so no staff name or personal address can appear.
"""

from __future__ import annotations

import io
from html import escape

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from ..reports.common import fmt_dt
from ..reports.render_html import CSS
from ..reports.render_pdf import BODY, H1, H2, SMALL, _bullets, _e, _p, _table

LIMITS = [
    "Passive sources only: nothing was probed, logged into or attacked.",
    "Only what these sources show is covered; other exposure can exist.",
    "Personal names and addresses are masked; staff are not profiled.",
]


def _detail_text(detail: dict) -> str:
    parts = []
    for k, v in detail.items():
        if isinstance(v, list):
            v = ", ".join(str(x) for x in v[:30]) + (" ..." if len(v) > 30 else "")
        parts.append(f"{k.replace('_', ' ')}: {v}")
    return "; ".join(parts)


def _counts_line(view: dict) -> str:
    c = view["counts"]
    return (
        f"High: {c['high']} | Medium: {c['medium']} | Low: {c['low']} | Info: {c['info']} | "
        f"Total: {sum(c.values())}"
    )


def render_html(view: dict) -> str:
    title = f"VanishTrace domain exposure report: {view['domain']}"
    rows = "".join(
        f"<tr><td>{escape(f['severity'])}</td><td>{escape(f['title'])}</td>"
        f"<td>{escape(f['source'])}</td><td>{escape(f['evidence_date'] or fmt_dt(f['found_at']))}"
        f"</td><td>{escape(_detail_text(f['detail']))}</td><td>{escape(f['fix'])}</td></tr>"
        for f in view["findings"]
    )
    sources = "".join(f"<li>{escape(k)}: {escape(v)}</li>" for k, v in view["sources"].items())
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; "
        "style-src 'unsafe-inline'\">"
        f"<title>{escape(title)}</title><style>{CSS}</style></head><body>"
        f"<h1>{escape(title)}</h1><p class='muted'>Scan {view['id']}, "
        f"{escape(fmt_dt(view['created_at']))}{' (mock data: test domain)' if view['mock'] else ''}"
        ". Organisational exposure only.</p>"
        f"<section class='counts' id='counts'><h2>Counts</h2><p>{escape(_counts_line(view))}</p>"
        "</section><h2>Findings</h2><table><tr><th>Severity</th><th>Finding</th><th>Source</th>"
        "<th>Date</th><th>Details (masked)</th><th>Fix</th></tr>" + rows + "</table>"
        f"<h2>Sources</h2><ul>{sources}</ul><h2>Limits</h2><ul>"
        + "".join(f"<li>{escape(x)}</li>" for x in LIMITS)
        + "</ul></body></html>"
    )


def render_pdf(view: dict) -> bytes:
    buf = io.BytesIO()
    title = f"VanishTrace domain exposure report: {view['domain']}"
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title=title,
        author="VanishTrace",
    )
    rows = [
        [
            f["severity"],
            f["title"],
            f["source"],
            f["evidence_date"] or fmt_dt(f["found_at"]),
            _detail_text(f["detail"]),
            f["fix"],
        ]
        for f in view["findings"]
    ]
    story = [
        Paragraph(_e(title), H1),
        _p(
            f"Scan {view['id']}, {fmt_dt(view['created_at'])}"
            f"{' (mock data: test domain)' if view['mock'] else ''}. Organisational exposure only.",
            SMALL,
        ),
        Spacer(1, 3 * mm),
        Paragraph("Counts", H2),
        _p(_counts_line(view), BODY),
        Paragraph("Findings", H2),
        _table(
            ["Severity", "Finding", "Source", "Date", "Details (masked)", "Fix"],
            rows,
            [16, 38, 16, 20, 45, 45],
        ),
        Paragraph("Sources", H2),
        _bullets([f"{k}: {v}" for k, v in view["sources"].items()]),
        Paragraph("Limits", H2),
        _bullets(LIMITS),
    ]
    doc.build(story)
    return buf.getvalue()
