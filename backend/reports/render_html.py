"""HTML rendering of a report snapshot, simple or technical.

A self-contained file: inline CSS, no scripts, no external resources (a Content Security
Policy forbids them). Every value is escaped: finding text comes from scans and is untrusted.
The counts box and the "F12 ... status" lines use the same wording in both versions.
"""

from __future__ import annotations

from html import escape

from .common import SECTIONS, consent_text, counts_lines, fmt_dt, n, plain_summary, recovery_lines

CSS = """
body{font:14px/1.5 system-ui,'Segoe UI',Roboto,sans-serif;color:#1d232b;max-width:960px;
margin:24px auto;padding:0 16px}
h1{font-size:20px;margin:0 0 4px}h2{font-size:16px;margin:24px 0 8px;border-bottom:1px solid
#d8dce2;padding-bottom:4px}.muted{color:#5d6673}.warn{background:#fff8e6;border:1px solid
#e6cf8f;color:#8a5a00;padding:8px 12px;border-radius:3px}table{border-collapse:collapse;
width:100%;margin:8px 0}th,td{border-bottom:1px solid #eceef1;padding:4px 6px;text-align:left;
vertical-align:top;font-size:13px}th{color:#5d6673;font-size:12px;text-transform:uppercase}
.counts{border:1px solid #d8dce2;border-radius:4px;padding:8px 12px;background:#fafbfc}
.counts p{margin:2px 0}.ai{border-left:3px solid #2b4c7e;padding:4px 10px;background:#f4f6fa}
code{font-family:ui-monospace,Consolas,monospace;font-size:12px}
"""


def _e(value) -> str:
    return escape("" if value is None else str(value))


def _counts(snap: dict) -> str:
    return (
        '<section class="counts" id="counts"><h2>Counts</h2>'
        + "".join(f"<p>{_e(line)}</p>" for line in counts_lines(snap))
        + "</section>"
    )


def _finding_line_simple(f: dict) -> str:
    return (
        f"<li><code>{_e(f['ref'])}</code> · <strong>{_e(f['status_word'])}</strong> · "
        f"{_e(f['label'])}: {_e(f['value'])}"
        f"{' · came back after erasure' if f['returned'] else ''}</li>"
    )


def _section_simple(name: str, snap: dict) -> str:
    fs = snap["findings"]
    if name == "summary":
        return f"<h2>Summary</h2><p>{_e(plain_summary(snap))}</p>"
    if name == "findings":
        out = ["<h2>Findings</h2>"]
        for level, title in (
            ("high", "High risk"),
            ("medium", "Medium risk"),
            ("low", "Low risk"),
            (None, "Not scored"),
        ):
            group = [f for f in fs if f["level"] == level]
            if not group:
                continue
            out.append(f"<h3>{_e(title)}</h3><p class='muted'>{_e(group[0]['why'])}</p><ul>")
            out += [_finding_line_simple(f) for f in group]
            out.append("</ul>")
        if not fs:
            out.append("<p>Nothing was found by the sources VanishTrace checked.</p>")
        return "".join(out)
    if name == "erase":
        out = ["<h2>Erase results</h2>"]
        for status in ("erased", "pending", "refused", "cannot_remove"):
            group = [f for f in fs if f["status"] == status]
            word = group[0]["status_word"] if group else status.replace("_", " ")
            out.append(f"<h3>{_e(word.capitalize())} ({len(group)})</h3>")
            out.append(
                "<ul>" + "".join(_finding_line_simple(f) for f in group) + "</ul>"
                if group
                else "<p class='muted'>None.</p>"
            )
        jobs = snap["erase"]["jobs"]
        if jobs:
            changed = sum(j["changed"] for j in jobs)
            out.append(
                f"<p>On this computer: {n(changed, 'file', 'files')} deleted or cleaned in "
                f"{n(len(jobs), 'erase run', 'erase runs')}.</p>"
            )
        return "".join(out)
    if name == "forensics":
        return (
            "<h2>What could still be recovered</h2><ul>"
            + "".join(f"<li>{_e(x)}</li>" for x in recovery_lines(snap))
            + "</ul>"
        )
    if name == "next":
        return (
            "<h2>Next steps</h2><ol>"
            + "".join(f"<li>{_e(x)}</li>" for x in snap["next_steps"]["simple"])
            + "</ol>"
        )
    return ""


def _section_technical(name: str, snap: dict) -> str:
    fs, case = snap["findings"], snap["case"]
    if name == "summary":
        c = case["consent"]
        rows = [
            ("Report", f"{snap['kind']} report, generated {fmt_dt(snap['generated_at'])}"),
            ("Case", f"scan {case['scan_id']} ({case['mode']})"),
            ("Scope", f"email {case['email']}; usernames {', '.join(case['usernames']) or 'none'}"),
            (
                "Scan times",
                f"started {fmt_dt(case['created_at'])}, finished {fmt_dt(case['finished_at'])}",
            ),
            (
                "Re-scans",
                ", ".join(f"#{r['id']} {fmt_dt(r['created_at'])}" for r in case["rescans"])
                or "none",
            ),
            ("Consent", consent_text(c)),
            ("Mock findings left out", case["mock_left_out"]),
            ("Tool versions", ", ".join(f"{k} {v}" for k, v in snap["tool_versions"].items())),
        ]
        return (
            "<h2>Summary</h2><table>"
            + "".join(f"<tr><th>{_e(k)}</th><td>{_e(v)}</td></tr>" for k, v in rows)
            + "</table>"
        )
    if name == "findings":
        out = [
            "<h2>Findings</h2><table><tr><th>Ref</th><th>Status</th><th>Source</th>"
            "<th>Value (masked)</th><th>Confidence</th><th>Risk</th><th>Scoring factors</th></tr>"
        ]
        for f in fs:
            factors = "; ".join(f"{r['factor']} {r['points']}: {r['reason']}" for r in f["reasons"])
            out.append(
                f"<tr><td><code>{_e(f['ref'])}</code></td><td>{_e(f['status_word'])}</td>"
                f"<td>{_e(f['source'])}</td><td>{_e(f['value'])}</td>"
                f"<td>{f['confidence']:.2f}</td><td>{_e(f['risk'])} {_e(f['level'] or '')}</td>"
                f"<td>{_e(factors)}</td></tr>"
            )
        return "".join(out) + "</table>"
    if name == "erase":
        out = [
            "<h2>Erase results</h2><table><tr><th>Ref</th><th>Status</th><th>Method</th>"
            "<th>Verified</th><th>Evidence</th></tr>"
        ]
        for f in fs:
            a = f["action"] or {}
            out.append(
                f"<tr><td><code>{_e(f['ref'])}</code></td><td>{_e(f['status_word'])}</td>"
                f"<td>{_e(a.get('method', '—'))}</td><td>{_e(fmt_dt(a.get('verified_at')))}</td>"
                f"<td>{_e(', '.join(f'{k}={v}' for k, v in (a.get('evidence') or {}).items()))}"
                f"</td></tr>"
            )
        out.append(
            "</table><h3>Erase runs on this computer</h3><table><tr><th>Job</th>"
            "<th>What</th><th>Status</th><th>Changed</th><th>Failed</th><th>Left</th>"
            "<th>When</th></tr>"
        )
        for j in snap["erase"]["jobs"]:
            out.append(
                f"<tr><td>#{j['job_id']}</td><td>{_e(j['kind'])}</td><td>{_e(j['status'])}"
                f"</td><td>{j['changed']}</td><td>{j['failed']}</td><td>{j['remaining']}"
                f"</td><td>{_e(fmt_dt(j['run_at']))}</td></tr>"
            )
        out.append(
            "</table><h3>Erasure requests</h3><table><tr><th>Organisation</th><th>Law</th>"
            "<th>Status</th><th>Sent</th><th>Reply due</th></tr>"
        )
        for r in snap["erase"]["requests"]:
            out.append(
                f"<tr><td>{_e(r['organisation'])}</td><td>{_e(r['law'].upper())}</td>"
                f"<td>{_e(r['status'].replace('_', ' '))}</td><td>{_e(r['sent_at'] or '—')}</td>"
                f"<td>{_e(r['due_at'] or '—')}</td></tr>"
            )
        return "".join(out) + "</table>"
    if name == "forensics":
        runs = snap["forensics"]
        if not runs:
            return (
                "<h2>Forensics</h2><p>No forensic test imported. Method: "
                "docs/forensic-test.md (test VM, planted markers, raw image search, "
                "Autopsy).</p>"
            )
        out = ["<h2>Forensics</h2>"]
        for r in runs:
            out.append(
                f"<p>Run #{r['id']} ({_e(r['method'])}, {_e(fmt_dt(r['created_at']))}): "
                f"{r['found']} of {r['total']} markers found. Target SHA-256: "
                f"<code>{_e(r['target_sha256'] or 'n/a (folder search)')}</code></p>"
                "<table><tr><th>Marker</th><th>Erased with</th><th>Result</th></tr>"
            )
            for m in r["markers"]:
                out.append(
                    f"<tr><td>{_e(m['label'])}</td><td>{_e(m['erase_with'])}</td><td>"
                    f"{'found (' + str(m['hits']) + ' hits)' if m['found'] else 'not found'}"
                    "</td></tr>"
                )
            out.append("</table>")
        return "".join(out)
    if name == "next":
        return (
            "<h2>Next steps</h2><ul>"
            + "".join(f"<li>{_e(x)}</li>" for x in snap["next_steps"]["technical"])
            + "</ul>"
        )
    return ""


def render(snap: dict, version: str) -> str:
    if version not in ("simple", "technical"):
        raise ValueError("version must be simple or technical")
    section = _section_simple if version == "simple" else _section_technical
    title = f"VanishTrace {snap['kind']} report ({version})"
    body = [
        f"<h1>{_e(title)}</h1>",
        f"<p class='muted'>Generated {_e(fmt_dt(snap['generated_at']))} for case "
        f"{snap['case']['scan_id']}. Contains personal data: keep it private.</p>",
        _counts(snap),
    ]
    if snap.get("explanation_ai"):
        body.append(
            "<h2>Explanation</h2><div class='ai'><p>"
            + _e(snap["explanation_ai"])
            + "</p><p class='muted'>Written by the local assistant. All numbers and "
            "statuses in this report come from VanishTrace's records, not from the "
            "assistant.</p></div>"
        )
    for name in SECTIONS[snap["kind"]]:
        if name == "forensics" and snap["kind"] == "trace" and not snap["forensics"]:
            continue
        body.append(section(name, snap))
    body.append(
        "<h2>Limits</h2><ul>" + "".join(f"<li>{_e(x)}</li>" for x in snap["limits"]) + "</ul>"
    )
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; "
        "style-src 'unsafe-inline'\">"
        f"<title>{_e(title)}</title><style>{CSS}</style></head><body>"
        + "".join(body)
        + "</body></html>"
    )
