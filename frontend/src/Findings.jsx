import { useEffect, useState } from "react";
import { api } from "./api.js";
import { sourceLabel, typeLabel } from "./labels.js";
import { VerificationSummary } from "./Report.jsx";
import { IdentityGraph, RiskBadge, RiskReasons, RiskPanel } from "./Risk.jsx";
import ScheduleBox from "./Schedule.jsx";

const fmt = (iso) => (iso ? new Date(iso).toLocaleString() : "—");
const RUNNING = new Set(["queued", "running"]);

function Detail({ detail }) {
  const entries = Object.entries(detail || {}).filter(
    ([, v]) => v !== "" && v !== null && !(Array.isArray(v) && v.length === 0),
  );
  if (!entries.length) return null;
  return (
    <dl className="detail">
      {entries.map(([k, v]) => (
        <div key={k}>
          <dt>{k.replaceAll("_", " ")}</dt>
          {/* Source text is untrusted: rendered as plain text, never as HTML or links. */}
          <dd>{typeof v === "object" ? (Array.isArray(v) ? v.join(", ") : JSON.stringify(v)) : String(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

function FindingRow({ f, onDecide, askAssistant }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <tr>
        <td>
          <RiskBadge risk={f.risk} level={f.risk_level} />
        </td>
        <td className="value">
          <div className="break">
            {f.value}
            {f.is_mock && <span className="tag dev">mock</span>}
            {f.returned_at && <span className="tag expired">returned</span>}
            {f.status !== "found" && (
              <span className={`tag ${f.status}`}>{f.status.replace("_", " ")}</span>
            )}
          </div>
          <span className="muted small">
            {typeLabel(f.type)} · {sourceLabel(f.source)}
          </span>
        </td>
        <td data-label="Confidence">{Math.round(f.confidence * 100)}%</td>
        <td data-label="Evidence date" className="nowrap">
          {f.evidence_date || "—"}
        </td>
        <td data-label="Match" className="st">
          {f.confirmation === null ? (
            <span className="muted">n/a</span>
          ) : (
            <span className={`tag ${f.confirmation}`}>{f.confirmation}</span>
          )}
        </td>
        <td className="actions">
          {f.confirmation === "unconfirmed" && (
            <>
              <button onClick={() => onDecide(f.id, "confirmed")}>Mine</button>
              <button className="secondary" onClick={() => onDecide(f.id, "rejected")}>
                Not mine
              </button>
            </>
          )}
          <button className="secondary" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? "Hide" : "Details"}
          </button>
        </td>
      </tr>
      {open && (
        <tr className="detail-row">
          <td colSpan={6}>
            <RiskReasons factors={f.risk_factors} />
            <Detail detail={{ ...f.detail, found_at: fmt(f.found_at) }} />
            <button
              className="secondary"
              onClick={() =>
                askAssistant(`Explain finding #${f.id} in simple words. What should I do about it?`)
              }
            >
              Ask the assistant about this
            </button>
          </td>
        </tr>
      )}
    </>
  );
}

export default function Findings({ selected, setSelected, setNotice, askAssistant }) {
  const [scans, setScans] = useState([]);
  const [scan, setScan] = useState(null);
  const [filter, setFilter] = useState("all");

  useEffect(() => {
    api.scans().then(setScans).catch((e) => setNotice({ kind: "error", text: e.message }));
  }, [setNotice, scan?.status]);

  // Open the newest scan, so the page does not start with only a list.
  useEffect(() => {
    if (!selected && scans.length) setSelected(Math.max(...scans.map((s) => s.id)));
  }, [selected, scans, setSelected]);

  useEffect(() => {
    if (!selected) {
      setScan(null);
      return undefined;
    }
    let timer;
    let stop = false;
    const load = async () => {
      try {
        const s = await api.scan(selected);
        if (stop) return;
        setScan(s);
        if (RUNNING.has(s.status)) timer = setTimeout(load, 2000);
      } catch (e) {
        setNotice({ kind: "error", text: e.message });
      }
    };
    load();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [selected, setNotice]);

  const match = {
    all: () => true,
    high: (f) => f.risk_level === "high",
    medium: (f) => f.risk_level === "medium",
    low: (f) => f.risk_level === "low",
    review: (f) => f.confirmation === "unconfirmed",
  };
  const shown = scan ? scan.findings.filter(match[filter]) : [];

  const decide = async (id, decision) => {
    try {
      await api.confirmFinding(id, decision);
      // One decision can change other findings' scores and links: reload the whole scan.
      setScan(await api.scan(scan.id));
      setScans(await api.scans());
    } catch (e) {
      setNotice({ kind: "error", text: e.message });
    }
  };

  return (
    <>
      <section className="panel">
        <h2>Scans</h2>
        <table>
          <thead>
            <tr>
              <th>#</th>
              <th>Mode</th>
              <th>Email</th>
              <th>Usernames</th>
              <th>Status</th>
              <th>Findings</th>
              <th>Unconfirmed</th>
              <th>Started</th>
            </tr>
          </thead>
          <tbody>
            {scans.length === 0 && (
              <tr>
                <td colSpan={8} className="muted">
                  No scans yet.
                </td>
              </tr>
            )}
            {scans.map((s) => (
              <tr
                key={s.id}
                className={`clickable ${s.id === selected ? "selected" : ""}`}
                onClick={() => setSelected(s.id)}
              >
                <td>{s.id}</td>
                <td>{s.mode}</td>
                <td>{s.email}</td>
                <td>{s.usernames.join(", ") || "—"}</td>
                <td>
                  <span className={`tag ${s.status}`}>{s.status}</span>
                  {s.mock && <span className="tag dev">mock</span>}
                </td>
                <td>{s.findings}</td>
                <td>{s.unconfirmed}</td>
                <td>{fmt(s.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {scan && (
        <>
          {scan.mock && (
            <p className="notice warn">
              This scan used mock data for network sources (dev-verified account). These are
              not real results.
            </p>
          )}
          {!RUNNING.has(scan.status) && <VerificationSummary v={scan.verification} />}
          {!RUNNING.has(scan.status) && <RiskPanel scan={scan} />}

          <section className="panel">
            <h2>Findings</h2>
            <p className="muted">
              Username matches only mean the name exists on that site. They stay unconfirmed
              until you mark them as yours or not yours.
            </p>
            <div className="filters" role="group" aria-label="Filter findings">
              {[
                ["all", "All"],
                ["high", "High"],
                ["medium", "Medium"],
                ["low", "Low"],
                ["review", "To review"],
              ].map(([k, label]) => (
                <button
                  key={k}
                  className={filter === k ? "filter on" : "filter"}
                  aria-pressed={filter === k}
                  onClick={() => setFilter(k)}
                >
                  {label} <span>{scan.findings.filter(match[k]).length}</span>
                </button>
              ))}
            </div>
            <table className="cards">
              <thead>
                <tr>
                  <th>Risk</th>
                  <th>Finding</th>
                  <th>Confidence</th>
                  <th>Evidence date</th>
                  <th>Match</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {scan.findings.length === 0 && (
                  <tr>
                    <td colSpan={6} className="muted">
                      {RUNNING.has(scan.status) ? "Scan in progress…" : "Nothing found by the sources that ran."}
                    </td>
                  </tr>
                )}
                {scan.findings.length > 0 && shown.length === 0 && (
                  <tr>
                    <td colSpan={6} className="muted">
                      No findings match this filter.
                    </td>
                  </tr>
                )}
                {shown.map((f) => (
                  <FindingRow key={f.id} f={f} onDecide={decide} askAssistant={askAssistant} />
                ))}
              </tbody>
            </table>
          </section>

          <section className="panel">
            <h2>
              Scan #{scan.id} sources <span className={`tag ${scan.status}`}>{scan.status}</span>
              {scan.rescan_of && <span className="muted small"> re-scan of #{scan.rescan_of}</span>}
              {!RUNNING.has(scan.status) && (
                <button
                  className="secondary right"
                  onClick={async () => {
                    try {
                      const r = await api.rescan(scan.id);
                      setSelected(r.scan_id);
                    } catch (e) {
                      setNotice({ kind: "error", text: e.message, reason: e.reason });
                    }
                  }}
                >
                  Re-scan and check
                </button>
              )}
            </h2>
            <ScheduleBox key={scan.rescan_of || scan.id} scan={scan} setNotice={setNotice} />
            <table>
              <thead>
                <tr>
                  <th>Source</th>
                  <th>Status</th>
                  <th>Found</th>
                  <th>Message</th>
                </tr>
              </thead>
              <tbody>
                {scan.sources.map((s) => (
                  <tr key={s.source}>
                    <td>{sourceLabel(s.source)}</td>
                    <td>
                      <span className={`tag ${s.status}`}>{s.status}</span>
                      {s.mock && <span className="tag dev">mock</span>}
                    </td>
                    <td>{s.found}</td>
                    <td className="muted">{s.message || ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          {!RUNNING.has(scan.status) && <IdentityGraph graph={scan.graph} />}

          <section className="panel">
            <details>
              <summary>
                <strong>Guided searches</strong>{" "}
                <span className="muted">
                  — open these yourself; VanishTrace does not fetch them
                </span>
              </summary>
              <table>
                <tbody>
                  {scan.guided_queries.map((q) => (
                    <tr key={q.url}>
                      <td>{q.engine}</td>
                      <td className="mono">{q.query}</td>
                      <td className="muted">{q.purpose}</td>
                      <td>
                        <a href={q.url} target="_blank" rel="noopener noreferrer">
                          Open
                        </a>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          </section>
        </>
      )}
    </>
  );
}
