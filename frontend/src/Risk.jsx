import { useState } from "react";

const FACTOR_LABELS = {
  sensitivity: "Data sensitivity",
  breach: "Breach history",
  age: "Account age",
  links: "Links",
  weight: "Weight",
  note: "Note",
};

export function RiskBadge({ risk, level }) {
  if (risk === null || risk === undefined) return <span className="muted">not scored</span>;
  return (
    <span className={`risk ${level}`}>
      <strong>{risk}</strong> {level}
    </span>
  );
}

export function RiskReasons({ factors }) {
  if (!factors?.length) return null;
  return (
    <table className="reasons">
      <thead>
        <tr>
          <th>Why this score</th>
          <th className="num">Points</th>
          <th>Reason</th>
        </tr>
      </thead>
      <tbody>
        {factors.map((x, i) => (
          <tr key={i}>
            <td>{FACTOR_LABELS[x.factor] || x.factor}</td>
            <td className="num">
              {x.factor === "weight" ? `×${x.points}` : x.factor === "note" ? "" : `+${x.points}`}
            </td>
            <td>{x.reason}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const LEVELS = [
  ["high", "High"],
  ["medium", "Medium"],
  ["low", "Low"],
];

// Risk of one scan: the highest score on a 0-100 meter, and how the findings split by level.
// Mock findings never mix with real ones: they are only counted when the scan has nothing
// else, and then the panel says so.
export function RiskPanel({ scan }) {
  const rated = scan.findings.filter(
    (f) => f.risk !== null && f.confirmation !== "rejected" && f.status !== "erased",
  );
  const real = rated.filter((f) => !f.is_mock);
  const demo = real.length === 0 && rated.length > 0;
  const used = demo ? rated : real;
  const top = used.reduce((m, f) => (m === null || f.risk > m.risk ? f : m), null);
  const split = LEVELS.map(([k, label]) => [k, label, used.filter((f) => f.risk_level === k).length]);
  const s = scan.risk_summary;
  return (
    <section className="panel riskpanel">
      <div className="hero">
        <div className="muted">
          Highest risk {demo && <span className="tag dev">test data, not real results</span>}
        </div>
        <div className="score">
          <strong>{top ? top.risk : "–"}</strong>
          <span>{top ? `of 100 · ${top.risk_level}` : "nothing scored"}</span>
        </div>
        <div
          className="meter"
          role="img"
          aria-label={top ? `Highest risk ${top.risk} of 100, ${top.risk_level}` : "No risk score"}
        >
          {top && <span className={`fill ${top.risk_level}`} style={{ width: `${top.risk}%` }} />}
          <i style={{ left: "30%" }} />
          <i style={{ left: "60%" }} />
        </div>
        <div className="scale muted small" aria-hidden="true">
          <span style={{ width: "30%" }}>Low</span>
          <span style={{ width: "30%" }}>Medium 30+</span>
          <span style={{ width: "40%" }}>High 60+</span>
        </div>
      </div>
      <div className="split">
        <div className="muted">Findings by risk</div>
        <div className="splitbar" aria-hidden="true">
          {split.map(([k, label, n]) =>
            n > 0 ? <span key={k} className={k} style={{ flexGrow: n }} title={`${label}: ${n}`} /> : null,
          )}
        </div>
        <ul>
          {split.map(([k, label, n]) => (
            <li key={k}>
              <i className={k} />
              <span>{label}</span>
              <strong>{n}</strong>
            </li>
          ))}
        </ul>
      </div>
      <details className="small muted">
        <summary>How the score works</summary>
        Score 0–100 = data sensitivity (up to 40) + breach history (25) + account age (15) + links to
        other findings (20). Unconfirmed username matches count at half. Open a finding's details to
        see every point.
        {s &&
          ` Left out of real totals: ${s.excluded_mock} mock, ${s.excluded_rejected} marked not yours, ${s.not_scored} not scored.`}
      </details>
    </section>
  );
}

const ROW = 24;
const KIND_LABEL = { site: "site", username: "user", name: "name" };

export function IdentityGraph({ graph }) {
  const [hover, setHover] = useState(null); // {type: 'id'|'finding', key}
  if (!graph) return null;
  const ids = graph.identifiers;
  const findings = graph.findings.filter((f) => f.identifiers.length > 0);
  if (!ids.length) {
    return (
      <section className="panel">
        <h2>Identity graph</h2>
        <p className="muted">No shared identifiers in this scan.</p>
      </section>
    );
  }
  const height = Math.max(ids.length, findings.length) * ROW + 16;
  const idY = Object.fromEntries(ids.map((x, i) => [x.key, 16 + i * ROW]));
  const fY = Object.fromEntries(findings.map((f, i) => [f.id, 16 + i * ROW]));
  const active = (key, fid) =>
    !hover ||
    (hover.type === "id" && hover.key === key) ||
    (hover.type === "finding" && hover.key === fid);
  const trim = (t, n) => (t.length > n ? `${t.slice(0, n - 1)}…` : t);

  return (
    <section className="panel">
      <h2>Identity graph</h2>
      <p className="muted small">
        Left: sites, usernames and names these findings reveal. Right: the findings. A line means
        the finding reveals that identifier. Identifiers shared by several findings are what make
        a profile easy to piece together. Your scanned email is left out, since every finding
        comes from it. Point at an item to highlight its links.
      </p>
      <svg className="graph" viewBox={`0 0 960 ${height}`} role="img" aria-label="Identity graph">
        {findings.map((f) =>
          f.identifiers.map((key) => (
            <line
              key={`${f.id}-${key}`}
              x1={300}
              y1={idY[key]}
              x2={560}
              y2={fY[f.id]}
              className={active(key, f.id) ? "edge on" : "edge"}
            />
          )),
        )}
        {ids.map((x) => (
          <g
            key={x.key}
            onMouseEnter={() => setHover({ type: "id", key: x.key })}
            onMouseLeave={() => setHover(null)}
          >
            <text x={10} y={idY[x.key] + 4} className="kind">
              {KIND_LABEL[x.kind] || x.kind}
            </text>
            <text
              x={50}
              y={idY[x.key] + 4}
              className={x.findings.length > 1 ? "label shared" : "label"}
            >
              {trim(x.label, 30)} {x.findings.length > 1 ? `(${x.findings.length})` : ""}
            </text>
            <circle cx={300} cy={idY[x.key]} r={4} className="node" />
          </g>
        ))}
        {findings.map((f) => (
          <g
            key={f.id}
            onMouseEnter={() => setHover({ type: "finding", key: f.id })}
            onMouseLeave={() => setHover(null)}
          >
            <circle cx={560} cy={fY[f.id]} r={4} className="node finding" />
            <text x={572} y={fY[f.id] + 4} className="label">
              {trim(f.label, 52)}
            </text>
          </g>
        ))}
      </svg>
    </section>
  );
}
