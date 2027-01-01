import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";

const fmt = (iso) => (iso ? new Date(iso).toLocaleString() : "—");

function Downloads({ report, warning }) {
  const [open, setOpen] = useState(false);
  if (!open) {
    return (
      <button className="secondary" onClick={() => setOpen(true)}>
        Download…
      </button>
    );
  }
  return (
    <div className="notice warn small">
      <p>{warning}</p>
      <p>
        {["simple", "technical"].map((v) =>
          ["pdf", "html"].map((f) => (
            <a
              key={`${v}-${f}`}
              className="linkbtn"
              href={`/api/reports/${report.id}/${v}.${f}?acknowledge=1`}
              download
            >
              {v} {f.toUpperCase()}
            </a>
          )),
        )}
        <button className="secondary" onClick={() => setOpen(false)}>
          Cancel
        </button>
      </p>
    </div>
  );
}

function Share({ report, onDone, setNotice }) {
  const [open, setOpen] = useState(false);
  const [email, setEmail] = useState("");
  if (!report.can_share) return null;
  if (!open) {
    return (
      <button className="secondary" onClick={() => setOpen(true)}>
        Send to the consenting person…
      </button>
    );
  }
  return (
    <form
      className="notice warn small"
      onSubmit={async (e) => {
        e.preventDefault();
        try {
          const r = await api.shareReport(report.id, email);
          setNotice({ kind: "ok", text: `Report sent to ${r.sent_to}.` });
          setOpen(false);
          onDone();
        } catch (err) {
          setNotice({ kind: "error", text: err.message });
        }
      }}
    >
      <p>
        A report about someone else can only be sent to the email address that gave consent. Type it
        to confirm. Both PDF versions are attached.
      </p>
      <div className="row">
        <input type="email" required placeholder="Their email address" value={email} onChange={(e) => setEmail(e.target.value)} />
        <button>Send report</button>
        <button type="button" className="secondary" onClick={() => setOpen(false)}>
          Cancel
        </button>
      </div>
    </form>
  );
}

export default function Reports({ caseId, setNotice }) {
  const [data, setData] = useState(null);
  const [kind, setKind] = useState("trace");
  const [explain, setExplain] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(
    () => api.reports().then(setData).catch((e) => setNotice({ kind: "error", text: e.message })),
    [setNotice],
  );
  useEffect(() => {
    load();
  }, [load]);
  if (!data) return null;

  const create = async () => {
    setBusy(true);
    setNotice(null);
    try {
      const r = await api.createReport(caseId, kind, explain);
      setNotice({
        kind: r.explanation_note ? "warn" : "ok",
        text: `Report #${r.id} created.${r.explanation_note ? ` ${r.explanation_note}` : ""}`,
      });
      load();
    } catch (e) {
      setNotice({ kind: "error", text: e.message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel">
      <h2>Reports</h2>
      <p className="muted">
        A report is a snapshot of this case. The simple and the technical version, as PDF or HTML, are
        all made from the same snapshot, so they always show the same counts and statuses. Personal
        identifiers are partly hidden.
      </p>
      <div className="row">
        <label className="inline">
          <input type="radio" checked={kind === "trace"} onChange={() => setKind("trace")} />
          Trace report (what was found)
        </label>
        <label className="inline">
          <input type="radio" checked={kind === "erase"} onChange={() => setKind("erase")} />
          Erase report (what was removed)
        </label>
        <label className="inline">
          <input type="checkbox" checked={explain} onChange={(e) => setExplain(e.target.checked)} />
          Add a plain-language explanation from the local assistant (no numbers; slow)
        </label>
        <button disabled={busy || !caseId} onClick={create}>
          {busy ? "Creating…" : `Create report for case #${caseId ?? "—"}`}
        </button>
      </div>
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>Kind</th>
            <th>Case</th>
            <th>Created</th>
            <th>Counts</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {data.reports.length === 0 && (
            <tr>
              <td colSpan={6} className="muted">
                No reports yet.
              </td>
            </tr>
          )}
          {data.reports.map((r) => (
            <tr key={r.id}>
              <td>{r.id}</td>
              <td>
                {r.kind} {r.explained && <span className="tag active">explained</span>}
              </td>
              <td>
                #{r.scan_id} ({r.mode})
              </td>
              <td>
                {fmt(r.created_at)}
                {r.shared_at && <div className="muted small">sent {fmt(r.shared_at)}</div>}
              </td>
              <td className="small">
                {r.counts.total} findings · {r.counts.statuses.erased} erased · {r.counts.statuses.pending} pending
              </td>
              <td>
                <Downloads report={r} warning={data.warning} />
                <Share report={r} onDone={load} setNotice={setNotice} />
                <button
                  className="secondary danger"
                  onClick={async () => {
                    if (!window.confirm(`Delete report #${r.id}? This cannot be undone.`)) return;
                    await api.deleteReport(r.id);
                    load();
                  }}
                >
                  Delete
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
