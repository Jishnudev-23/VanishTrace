import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";
import { JobPanel } from "./Erase.jsx";

const REQUEST_STATUSES = ["draft", "sent", "replied", "completed", "refused", "cannot_remove"];
const BROKER_STATUSES = ["to_do", "requested", "removed", "refused", "relisted"];
const label = (s) => s.replace("_", " ");

function useFindings(setNotice) {
  const [items, setItems] = useState([]);
  useEffect(() => {
    (async () => {
      const out = [];
      for (const s of (await api.scans()).filter((x) => x.mode === "self" && x.status !== "running")) {
        const d = await api.scan(s.id);
        for (const f of d.findings) {
          const usable =
            f.type === "account" ||
            f.type === "breach" ||
            f.type === "commit_email" ||
            (f.type === "username_account" && f.confirmation === "confirmed");
          if (usable && !out.some((o) => o.value === f.value)) out.push(f);
        }
      }
      setItems(out);
    })().catch((e) => setNotice({ kind: "error", text: e.message }));
  }, [setNotice]);
  return items;
}

function Requests({ setNotice }) {
  const findings = useFindings(setNotice);
  const [laws, setLaws] = useState([]);
  const [list, setList] = useState([]);
  const [form, setForm] = useState({ law: "gdpr", finding_id: "", organisation: "", name: "", ids: "", contact: "" });
  const [draft, setDraft] = useState(null);

  const load = useCallback(() => api.requests().then(setList), []);
  useEffect(() => {
    api.laws().then(setLaws);
    load().catch((e) => setNotice({ kind: "error", text: e.message }));
  }, [load, setNotice]);

  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const law = laws.find((l) => l.id === form.law);

  const makeDraft = async () => {
    setNotice(null);
    try {
      const d = await api.draftRequest({
        law: form.law,
        finding_id: form.finding_id ? Number(form.finding_id) : null,
        organisation: form.organisation,
        name: form.name,
        identifiers: form.ids.split(/\r?\n/).filter((x) => x.trim()),
      });
      setDraft(d);
    } catch (e) {
      setNotice({ kind: "error", text: e.message });
    }
  };

  const saveDraft = async () => {
    try {
      await api.saveRequest({
        law: form.law,
        finding_id: form.finding_id ? Number(form.finding_id) : null,
        organisation: draft.organisation || form.organisation || "Unknown",
        contact: form.contact,
        subject: draft.subject,
        body: draft.body,
      });
      setDraft(null);
      setNotice({ kind: "ok", text: "Saved to the request tracker. Send it from your own email." });
      load();
    } catch (e) {
      setNotice({ kind: "error", text: e.message });
    }
  };

  return (
    <section className="panel">
      <h2>Erasure requests</h2>
      <p className="muted">
        VanishTrace drafts the letter; you review it and send it from your own email. Nothing is
        sent from the app. Track replies and deadlines below.
      </p>
      <div className="grid2">
        <label>
          Law
          <select value={form.law} onChange={set("law")}>
            {laws.map((l) => (
              <option key={l.id} value={l.id}>
                {l.title}
                {l.in_force ? "" : ` (from ${l.from})`}
              </option>
            ))}
          </select>
        </label>
        <label>
          About a finding (optional)
          <select value={form.finding_id} onChange={set("finding_id")}>
            <option value="">None: type the organisation</option>
            {findings.map((f) => (
              <option key={f.id} value={f.id}>
                {f.source}: {f.value}
                {f.is_mock ? " (mock)" : ""}
              </option>
            ))}
          </select>
        </label>
        <label>
          Organisation
          <input value={form.organisation} onChange={set("organisation")} placeholder="Filled from the finding if empty" />
        </label>
        <label>
          Their privacy contact (for your tracker)
          <input value={form.contact} onChange={set("contact")} placeholder="privacy@company.example" />
        </label>
        <label>
          Your full name (for the letter)
          <input value={form.name} onChange={set("name")} />
        </label>
        <label>
          Extra account details, one per line
          <textarea rows={2} value={form.ids} onChange={set("ids")} />
        </label>
      </div>
      {law && (
        <p className="muted small">
          When it applies: {law.when} Deadline: {law.deadline}
        </p>
      )}
      <div className="row">
        <button onClick={makeDraft}>Draft letter</button>
      </div>

      {draft && (
        <div className="job">
          {draft.warnings.map((w) => (
            <p key={w} className="notice warn">
              {w}
            </p>
          ))}
          <label>
            Subject
            <input value={draft.subject} onChange={(e) => setDraft({ ...draft, subject: e.target.value })} />
          </label>
          <label>
            Letter (edit before saving)
            <textarea rows={16} value={draft.body} onChange={(e) => setDraft({ ...draft, body: e.target.value })} />
          </label>
          <div className="row">
            <button onClick={saveDraft}>Save to tracker</button>
            <button className="secondary" onClick={() => navigator.clipboard.writeText(`${draft.subject}\n\n${draft.body}`)}>
              Copy
            </button>
          </div>
        </div>
      )}

      <table>
        <thead>
          <tr>
            <th>Organisation</th>
            <th>Law</th>
            <th>Status</th>
            <th>Sent</th>
            <th>Reply due</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {list.length === 0 && (
            <tr>
              <td colSpan={6} className="muted">
                No requests yet.
              </td>
            </tr>
          )}
          {list.map((r) => (
            <tr key={r.id}>
              <td>
                {r.organisation}
                <div className="muted small">{r.contact}</div>
              </td>
              <td>{r.law.toUpperCase()}</td>
              <td>
                <select
                  value={r.status}
                  aria-label={`Status for ${r.organisation}`}
                  onChange={async (e) => {
                    await api.requestStatus(r.id, e.target.value);
                    load();
                  }}
                >
                  {REQUEST_STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {label(s)}
                    </option>
                  ))}
                </select>
              </td>
              <td>{r.sent_at || "—"}</td>
              <td>
                {r.due_at || "—"} {r.overdue && <span className="tag expired">overdue</span>}
              </td>
              <td>
                <button className="secondary" onClick={() => navigator.clipboard.writeText(`${r.subject}\n\n${r.body}`)}>
                  Copy letter
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">
        "Completed" means the company says it deleted your data. The finding shows as pending until a
        re-scan checks it.
      </p>
    </section>
  );
}

function Brokers({ setNotice }) {
  const [list, setList] = useState([]);
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const load = useCallback(() => api.brokers().then(setList), []);
  useEffect(() => {
    load().catch((e) => setNotice({ kind: "error", text: e.message }));
  }, [load, setNotice]);

  return (
    <section className="panel">
      <h2>Data broker opt-outs</h2>
      <p className="muted">
        Add each people-search or data broker site that lists you, file the opt-out on its site, and
        record the result. Brokers often list people again, so removed entries get a re-check date.
      </p>
      <form
        className="row"
        onSubmit={async (e) => {
          e.preventDefault();
          try {
            await api.addBroker(name, url);
            setName("");
            setUrl("");
            load();
          } catch (err) {
            setNotice({ kind: "error", text: err.message });
          }
        }}
      >
        <input required placeholder="Broker name" value={name} onChange={(e) => setName(e.target.value)} />
        <input placeholder="Opt-out page (https://…)" value={url} onChange={(e) => setUrl(e.target.value)} />
        <button>Add</button>
      </form>
      <table>
        <thead>
          <tr>
            <th>Broker</th>
            <th>Status</th>
            <th>Requested</th>
            <th>Check again</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {list.length === 0 && (
            <tr>
              <td colSpan={5} className="muted">
                No brokers added.
              </td>
            </tr>
          )}
          {list.map((b) => (
            <tr key={b.id}>
              <td>{b.name}</td>
              <td>
                <select
                  value={b.status}
                  aria-label={`Status for ${b.name}`}
                  onChange={async (e) => {
                    await api.brokerStatus(b.id, e.target.value);
                    load();
                  }}
                >
                  {BROKER_STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {label(s)}
                    </option>
                  ))}
                </select>
              </td>
              <td>{b.requested_at || "—"}</td>
              <td>
                {b.follow_up_at || "—"} {b.due && <span className="tag pending">due</span>}
              </td>
              <td>
                {b.url && (
                  <a href={b.url} target="_blank" rel="noopener noreferrer" className="linkbtn">
                    Opt-out page
                  </a>
                )}
                <a href={b.search_url} target="_blank" rel="noopener noreferrer">
                  Search
                </a>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function DeleteFiles({ setNotice }) {
  const [paths, setPaths] = useState("");
  const [overwrite, setOverwrite] = useState(false);
  const [job, setJob] = useState(null);
  return (
    <section className="panel">
      <h2>Delete files and folders</h2>
      <p className="notice warn small">
        Deleting does not reliably destroy data. On SSDs, USB sticks and memory cards even an overwrite may
        not reach the old copy. Backups, restore points and synced copies stay. For whole drives use the
        secure erase guide below.
      </p>
      <label>
        Full paths, one per line
        <textarea rows={3} value={paths} onChange={(e) => setPaths(e.target.value)} />
      </label>
      <label className="inline">
        <input type="checkbox" checked={overwrite} onChange={(e) => setOverwrite(e.target.checked)} />
        Overwrite each file once before deleting (helps on traditional hard drives only; slow)
      </label>
      <div className="row">
        <button
          onClick={async () => {
            setNotice(null);
            try {
              const list = paths.split(/\r?\n/).map((x) => x.trim()).filter(Boolean);
              setJob(await api.previewFiles(list, overwrite));
            } catch (e) {
              setNotice({ kind: "error", text: e.message });
            }
          }}
        >
          Preview
        </button>
      </div>
      {job && <JobPanel job={job} onUpdate={setJob} setNotice={setNotice} />}
    </section>
  );
}

function Devices() {
  const [d, setD] = useState(null);
  useEffect(() => {
    api.devices().then(setD);
  }, []);
  if (!d) return null;
  return (
    <section className="panel">
      <h2>Wipe devices</h2>
      <p className="muted">
        VanishTrace does not run these steps: they erase the whole device, so you do them by hand.
        Menu names differ between versions; the steps say where settings usually are.
      </p>
      <p className="small">
        <strong>Before any wipe:</strong> {d.before.join(" ")}
      </p>
      {d.guides.map((g) => (
        <details key={g.id} className="device">
          <summary>
            <strong>{g.title}</strong> <span className="muted small">— {g.why}</span>
          </summary>
          <ol className="small">
            {g.steps.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ol>
          {g.warning && <p className="notice warn small">{g.warning}</p>}
        </details>
      ))}
    </section>
  );
}

function DeleteMyData({ setNotice, onWiped }) {
  const [p, setP] = useState(null);
  const [phrase, setPhrase] = useState("");
  const [dry, setDry] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.selfDeletePreview().then(setP).catch((e) => setNotice({ kind: "error", text: e.message }));
  }, [setNotice]);
  if (!p) return null;
  const size = (b) => (b >= 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.round(b / 1e3)} KB`);

  return (
    <section className="panel danger-zone">
      <h2>Last step: delete VanishTrace's own data</h2>
      <p className="notice warn">{p.warning}</p>
      <table>
        <tbody>
          {p.items.map((i) => (
            <tr key={i.path}>
              <td className="mono small">{i.path}</td>
              <td className="num">{i.files} files</td>
              <td className="num">{size(i.bytes)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="small">{p.key}</p>
      <div className="row">
        <button
          className="secondary"
          onClick={async () => setDry(await api.selfDelete({ dry_run: true }))}
        >
          Dry run
        </button>
        {dry && <span className="muted small">Dry run: {dry.files} files would be deleted. Nothing was changed.</span>}
      </div>
      <label>
        Type <code>{p.phrase}</code> to confirm
        <input value={phrase} onChange={(e) => setPhrase(e.target.value)} />
      </label>
      <button
        className="danger-solid"
        disabled={busy || phrase !== p.phrase}
        onClick={async () => {
          setBusy(true);
          try {
            onWiped(await api.selfDelete({ dry_run: false, confirm_text: phrase }));
          } catch (e) {
            setNotice({ kind: "error", text: e.message });
            setBusy(false);
          }
        }}
      >
        Delete all VanishTrace data
      </button>
    </section>
  );
}

export default function FullErase({ setNotice, onWiped }) {
  return (
    <>
      <p className="notice warn">
        Full Erase includes everything in Vanish Erase, plus the steps below. It works only on your
        own data and devices.
      </p>
      <Requests setNotice={setNotice} />
      <Brokers setNotice={setNotice} />
      <DeleteFiles setNotice={setNotice} />
      <Devices />
      <DeleteMyData setNotice={setNotice} onWiped={onWiped} />
    </>
  );
}
