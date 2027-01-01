import { useEffect, useState } from "react";
import { api } from "./api.js";
import Reports from "./Reports.jsx";

const fmt = (iso) => (iso ? new Date(iso).toLocaleString() : "—");

function Items({ items, extra }) {
  if (!items.length) return <p className="muted small">None.</p>;
  return (
    <table>
      <tbody>
        {items.map((i) => (
          <tr key={i.id}>
            <td>{i.source}</td>
            <td className="value">{i.value}</td>
            <td>{i.risk ?? "—"}</td>
            {extra && <td className="muted small">{extra(i)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function VerificationSummary({ v }) {
  if (!v) return null;
  const s = v.summary;
  const rows = [
    ["verified_erased", "Verified erased", "Not found again by a source that ran cleanly."],
    ["still_found", "Still found", "Deletion asked for, but the source still shows it."],
    ["returned", "Returned", "Was erased, and is back."],
    ["not_checkable", "Cannot be checked here", "Mailbox accounts: check by signing in."],
    ["gone_without_request", "Gone (no request)", "Not found again; not marked erased."],
    ["permanent", "Permanent", "Breach records."],
    ["new", "New", "Not in the original scan."],
  ];
  return (
    <section className="panel">
      <h2>Re-scan check against scan #{v.base_scan_id}</h2>
      <table>
        <tbody>
          {rows.map(([k, label, help]) => (
            <tr key={k}>
              <td>
                <strong>{label}</strong>
              </td>
              <td className="num">{s[k] ?? 0}</td>
              <td className="muted small">
                {help}
                {v.details[k]?.length > 0 && <div className="mono">{v.details[k].join(" · ")}</div>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">
        Sources that ran cleanly with real data: {s.sources_checked.join(", ") || "none"}. Only those
        can confirm that something is gone.
      </p>
    </section>
  );
}

function ForensicImport({ onDone, setNotice }) {
  return (
    <label>
      Import forensic results (the JSON file from tools/forensic/search_markers)
      <input
        type="file"
        accept="application/json,.json"
        onChange={async (e) => {
          const file = e.target.files?.[0];
          if (!file) return;
          try {
            const r = await api.importForensic(await file.text());
            setNotice({ kind: "ok", text: `Imported: ${r.found} of ${r.total} markers found.` });
            onDone();
          } catch (err) {
            setNotice({ kind: "error", text: err.message });
          }
          e.target.value = "";
        }}
      />
    </label>
  );
}

export default function Report({ setNotice }) {
  const [cases, setCases] = useState([]);
  const [id, setId] = useState(null);
  const [rep, setRep] = useState(null);

  useEffect(() => {
    api.cases().then((c) => {
      setCases(c);
      if (c.length && id === null) setId(c[0].id);
    }).catch((e) => setNotice({ kind: "error", text: e.message }));
  }, [setNotice, id]);

  const load = () => id && api.report(id).then(setRep).catch((e) => setNotice({ kind: "error", text: e.message }));
  useEffect(() => {
    load();
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <>
      <section className="panel">
        <h2>Before and after</h2>
        <div className="row">
          <label className="inline">
            Case
            <select value={id ?? ""} onChange={(e) => setId(Number(e.target.value))}>
              {cases.map((c) => (
                <option key={c.id} value={c.id}>
                  #{c.id} {c.mode} · {c.email} · {c.rescans} re-scan{c.rescans === 1 ? "" : "s"}
                </option>
              ))}
            </select>
          </label>
        </div>
        {!cases.length && <p className="muted">Run a scan first.</p>}
      </section>

      {rep && (
        <>
          <section className="panel">
            <h2>Summary</h2>
            <div className="summary">
              <div>
                <span className="muted">Before</span>
                <div className="count">{rep.before.total}</div>
                <span className="muted small">
                  {rep.before.levels.high} high · {rep.before.levels.medium} medium · {rep.before.levels.low} low
                </span>
              </div>
              {["erased", "pending", "found", "refused", "cannot_remove"].map((k) => (
                <div key={k}>
                  <span className="muted">{k.replace("_", " ")}</span>
                  <div className="count">{rep.after[k]}</div>
                </div>
              ))}
              <div>
                <span className="muted">returned</span>
                <div className="count">{rep.after.returned}</div>
              </div>
            </div>
            <p className="muted small">
              Scan #{rep.case.scan_id} ({rep.case.mode}) on {fmt(rep.case.created_at)}. Re-scans:{" "}
              {rep.case.rescans.map((r) => `#${r.id}`).join(", ") || "none yet"}.{" "}
              {rep.case.mock_findings_left_out > 0 && `${rep.case.mock_findings_left_out} mock findings left out.`}
            </p>
          </section>

          <section className="panel">
            <h2>Erased (verified)</h2>
            <Items
              items={rep.erased}
              extra={(i) => `${i.method?.replace(/_/g, " ") ?? ""} · ${fmt(i.verified_at)}`}
            />
          </section>
          <section className="panel">
            <h2>Pending</h2>
            <Items items={rep.pending} extra={(i) => i.reason} />
          </section>
          <section className="panel">
            <h2>What cannot be removed</h2>
            <Items items={rep.cannot_remove} extra={(i) => i.reason} />
          </section>
          {rep.returned.length > 0 && (
            <section className="panel">
              <h2>Returned</h2>
              <Items items={rep.returned} extra={(i) => `back since ${fmt(i.returned_at)}`} />
            </section>
          )}
          <section className="panel">
            <h2>Still found</h2>
            <Items items={rep.still_found} />
          </section>

          <section className="panel">
            <h2>On this PC</h2>
            {rep.local_erase.length === 0 ? (
              <p className="muted small">No erase jobs run yet.</p>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>Job</th>
                    <th>What</th>
                    <th>Status</th>
                    <th className="num">Changed</th>
                    <th className="num">Failed</th>
                    <th className="num">Left</th>
                    <th>When</th>
                  </tr>
                </thead>
                <tbody>
                  {rep.local_erase.map((j) => (
                    <tr key={j.job_id}>
                      <td>#{j.job_id}</td>
                      <td>{j.kind}</td>
                      <td>
                        <span className={`tag ${j.status}`}>{j.status}</span>
                      </td>
                      <td className="num">{j.changed}</td>
                      <td className="num">{j.failed}</td>
                      <td className="num">{j.remaining}</td>
                      <td>{fmt(j.run_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <p className="muted small">
              Erasure requests:{" "}
              {Object.entries(rep.requests)
                .map(([k, v]) => `${v} ${k.replace("_", " ")}`)
                .join(", ") || "none"}
              .
            </p>
          </section>

          <section className="panel">
            <h2>Forensic check</h2>
            {rep.forensic.length === 0 ? (
              <p className="muted small">
                No forensic results yet. See docs/forensic-test.md for the test VM procedure.
              </p>
            ) : (
              rep.forensic.map((f) => (
                <div key={f.id} className="job">
                  <p>
                    <strong>
                      {f.found} of {f.total} markers still found
                    </strong>{" "}
                    <span className="muted small">
                      ({f.method}, {fmt(f.created_at)})
                      {f.target_sha256 && <> · image SHA-256 <span className="mono">{f.target_sha256.slice(0, 16)}…</span></>}
                    </span>
                  </p>
                  <table>
                    <tbody>
                      {f.markers.map((m, i) => (
                        <tr key={i}>
                          <td>{m.label}</td>
                          <td className="muted small">{m.erase_with}</td>
                          <td>
                            <span className={`tag ${m.found ? "expired" : "active"}`}>
                              {m.found ? `found (${m.hits})` : "not found"}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ))
            )}
            <ForensicImport onDone={load} setNotice={setNotice} />
          </section>

          <Reports caseId={id} setNotice={setNotice} />

          <section className="panel">
            <h2>Limits of this report</h2>
            <ul className="small">
              {rep.limits.map((l) => (
                <li key={l}>{l}</li>
              ))}
            </ul>
          </section>
        </>
      )}
    </>
  );
}
