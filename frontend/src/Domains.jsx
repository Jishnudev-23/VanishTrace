import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";

const fmt = (iso) => (iso ? new Date(iso).toLocaleString() : "—");
const detailText = (d) =>
  Object.entries(d || {})
    .map(([k, v]) => `${k.replaceAll("_", " ")}: ${Array.isArray(v) ? v.slice(0, 30).join(", ") : v}`)
    .join("; ");

function ScanView({ scanId, setNotice }) {
  const [v, setV] = useState(null);
  const [warn, setWarn] = useState(false);
  useEffect(() => {
    let timer;
    const load = async () => {
      try {
        const x = await api.domainScan(scanId);
        setV(x);
        if (x.status === "queued" || x.status === "running") timer = setTimeout(load, 2000);
      } catch (e) {
        setNotice({ kind: "error", text: e.message });
      }
    };
    load();
    return () => clearTimeout(timer);
  }, [scanId, setNotice]);
  if (!v) return null;
  return (
    <div className="job">
      <h3>
        Scan #{v.id} of {v.domain} <span className={`tag ${v.status}`}>{v.status}</span>
        {v.mock && <span className="tag dev">mock: test domain</span>}
      </h3>
      <p className="small">
        High: {v.counts.high} · Medium: {v.counts.medium} · Low: {v.counts.low} · Info: {v.counts.info}
      </p>
      <table>
        <thead>
          <tr>
            <th>Severity</th>
            <th>Finding</th>
            <th>Source</th>
            <th>Date</th>
            <th>Details (masked)</th>
            <th>Fix</th>
          </tr>
        </thead>
        <tbody>
          {v.findings.map((f) => (
            <tr key={f.id}>
              <td>
                <span className={`sev ${f.severity}`}>{f.severity}</span>
              </td>
              <td>{f.title}</td>
              <td>{f.source}</td>
              <td>{f.evidence_date || fmt(f.found_at)}</td>
              <td className="small">{detailText(f.detail)}</td>
              <td className="small">{f.fix}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">
        Sources: {Object.entries(v.sources).map(([k, s]) => `${k.replaceAll("_", " ")} ${s}`).join(" · ")}
      </p>
      {!warn ? (
        <button className="secondary" onClick={() => setWarn(true)}>
          Download report…
        </button>
      ) : (
        <div className="notice warn small">
          The report can name your organisation's systems and weaknesses. Keep it private.{" "}
          <a className="linkbtn" href={`/api/domains/scans/${v.id}/report.pdf?acknowledge=1`} download>
            PDF
          </a>
          <a className="linkbtn" href={`/api/domains/scans/${v.id}/report.html?acknowledge=1`} download>
            HTML
          </a>
          <button className="secondary" onClick={() => setWarn(false)}>
            Cancel
          </button>
        </div>
      )}
    </div>
  );
}

function DomainRow({ d, reload, setNotice }) {
  const [urls, setUrls] = useState("");
  const [scanId, setScanId] = useState(d.scans[0]?.id ?? null);
  const verify = async () => {
    try {
      await api.verifyDomain(d.id);
      setNotice({ kind: "ok", text: `${d.name} is verified.` });
      reload();
    } catch (e) {
      setNotice({ kind: "error", text: e.message });
    }
  };
  const start = async () => {
    try {
      const r = await api.scanDomain(d.id, urls.split(/\r?\n/).map((x) => x.trim()).filter(Boolean));
      setScanId(r.scan_id);
      reload();
    } catch (e) {
      setNotice({ kind: "error", text: e.message, reason: e.reason });
    }
  };
  return (
    <section className="panel">
      <h2>
        {d.name}{" "}
        {d.verified ? (
          <span className="tag active">{d.test_domain ? "test domain" : "verified by DNS"}</span>
        ) : (
          <span className="tag pending">not verified</span>
        )}
      </h2>
      {!d.verified && (
        <div className="notice warn small">
          <p>Prove you control this domain. In your DNS settings, add this TXT record, then click Verify:</p>
          <table>
            <tbody>
              <tr>
                <th>Name</th>
                <td className="mono">{d.txt_name}</td>
              </tr>
              <tr>
                <th>Type</th>
                <td className="mono">TXT</td>
              </tr>
              <tr>
                <th>Value</th>
                <td className="mono">{d.txt_value}</td>
              </tr>
            </tbody>
          </table>
          <p>The record is checked again before every scan; remove it and scanning stops.</p>
          <button onClick={verify}>Verify</button>
        </div>
      )}
      {d.verified && (
        <>
          <label>
            Public document links on this domain to check (optional, one per line; the sitemap is
            read too)
            <textarea rows={2} value={urls} onChange={(e) => setUrls(e.target.value)} />
          </label>
          <div className="row">
            <button onClick={start}>Scan {d.name}</button>
            {d.scans.length > 0 && (
              <select value={scanId ?? ""} onChange={(e) => setScanId(Number(e.target.value))}>
                {d.scans.map((s) => (
                  <option key={s.id} value={s.id}>
                    Scan #{s.id} · {fmt(s.created_at)}
                  </option>
                ))}
              </select>
            )}
          </div>
        </>
      )}
      {scanId && <ScanView key={scanId} scanId={scanId} setNotice={setNotice} />}
    </section>
  );
}

export default function Domains({ setNotice }) {
  const [list, setList] = useState(null);
  const [name, setName] = useState("");
  const load = useCallback(
    () => api.domains().then(setList).catch((e) => setNotice({ kind: "error", text: e.message })),
    [setNotice],
  );
  useEffect(() => {
    load();
  }, [load]);
  if (!list) return null;
  return (
    <>
      <section className="panel">
        <h2>Domain recon</h2>
        <p className="muted">
          Checks what your organisation's domain exposes, from public sources only: certificate logs,
          DNS records, public documents, public code and the email address format. Only for a domain
          you prove you control with a DNS record, or a reserved test domain such as demo.example.com
          (mock data). No staff profiles: personal names and addresses are masked.
        </p>
        <form
          className="row"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              await api.addDomain(name);
              setName("");
              load();
            } catch (err) {
              setNotice({ kind: "error", text: err.message });
            }
          }}
        >
          <input required placeholder="yourcompany.com" value={name} onChange={(e) => setName(e.target.value)} />
          <button>Add domain</button>
        </form>
      </section>
      {list.map((d) => (
        <DomainRow key={d.id} d={d} reload={load} setNotice={setNotice} />
      ))}
    </>
  );
}
