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

export function RiskSummary({ summary }) {
  if (!summary) return null;
  const { levels } = summary;
  return (
    <section className="panel">
      <h2>Risk summary</h2>
      <div className="summary">
        <div>
          <span className="muted">Highest risk</span>
          <div>
            {summary.highest === null ? (
              <span className="muted">nothing counted</span>
            ) : (
              <RiskBadge risk={summary.highest} level={summary.overall_level} />
            )}
          </div>
        </div>
        <div>
          <span className="muted">High</span>
          <div className="count">{levels.high}</div>
        </div>
        <div>
          <span className="muted">Medium</span>
          <div className="count">{levels.medium}</div>
        </div>
        <div>
          <span className="muted">Low</span>
          <div className="count">{levels.low}</div>
        </div>
        <div className="muted small">
          Counted: {summary.counted}. Not counted: {summary.excluded_mock} mock,{" "}
          {summary.excluded_rejected} marked not yours, {summary.not_scored} not scored.
        </div>
      </div>
      <p className="muted small">
        Score 0–100 = data sensitivity (up to 40) + breach history (25) + account age (15) +
        links to other findings (20). Unconfirmed username matches count at half. High from 60,
        medium from 30. Open a finding's details to see every point.
      </p>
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
