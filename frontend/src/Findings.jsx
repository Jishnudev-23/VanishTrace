import { useEffect, useState } from "react";
import { api } from "./api.js";
import { VerificationSummary } from "./Report.jsx";
import { IdentityGraph, RiskBadge, RiskReasons, RiskSummary } from "./Risk.jsx";
import ScheduleBox from "./Schedule.jsx";

const fmt = (iso) => (iso ? new Date(iso).toLocaleString() : "—");
const SOURCE_LABELS = {
  inbox: "Inbox (.mbox)",
  file_meta: "File metadata",
  hibp: "Have I Been Pwned",
  github: "GitHub",
  maigret: "Maigret",
};
const label = (s) => SOURCE_LABELS[s] || s;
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

function FindingRow({ f, onDecide }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <tr>
        <td>
          <RiskBadge risk={f.risk} level={f.risk_level} />
        </td>
        <td>{label(f.source)}</td>
        <td>
          <code>{f.type}</code>
        </td>
        <td className="value">
          {f.value}
          {f.is_mock && <span className="tag dev">mock</span>}
          {f.returned_at && <span className="tag expired">returned</span>}
          {f.status !== "found" && <span className={`tag ${f.status}`}>{f.status.replace("_", " ")}</span>}
        </td>
        <td>{Math.round(f.confidence * 100)}%</td>
        <td>{f.evidence_date || "—"}</td>
        <td>{fmt(f.found_at)}</td>
        <td>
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
          <button className="secondary" onClick={() => setOpen(!open)}>
            {open ? "Hide" : "Details"}
          </button>
        </td>
      </tr>
      {open && (
        <tr className="detail-row">
          <td colSpan={9}>
            <RiskReasons factors={f.risk_factors} />
            <Detail detail={f.detail} />
          </td>
        </tr>
      )}
    </>
  );
}

export default function Findings({ selected, setSelected, setNotice }) {
  const [scans, setScans] = useState([]);
  const [scan, setScan] = useState(null);

  useEffect(() => {
    api.scans().then(setScans).catch((e) => setNotice({ kind: "error", text: e.message }));
  }, [setNotice, scan?.status]);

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
            {scan.mock && (
              <p className="notice warn">
                This scan used mock data for network sources (dev-verified account). These are
                not real results.
              </p>
            )}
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
                    <td>{label(s.source)}</td>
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

          {!RUNNING.has(scan.status) && <VerificationSummary v={scan.verification} />}
          {!RUNNING.has(scan.status) && <RiskSummary summary={scan.risk_summary} />}

          <section className="panel">
            <h2>Findings</h2>
            <p className="muted">
              Username matches only mean the name exists on that site. They stay unconfirmed
              until you mark them as yours or not yours.
            </p>
            <table>
              <thead>
                <tr>
                  <th>Risk</th>
                  <th>Source</th>
                  <th>Type</th>
                  <th>Value</th>
                  <th>Confidence</th>
                  <th>Evidence date</th>
                  <th>Found</th>
                  <th>Confirmation</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {scan.findings.length === 0 && (
                  <tr>
                    <td colSpan={9} className="muted">
                      {RUNNING.has(scan.status) ? "Scan in progress…" : "Nothing found by the sources that ran."}
                    </td>
                  </tr>
                )}
                {scan.findings.map((f) => (
                  <FindingRow key={f.id} f={f} onDecide={decide} />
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
