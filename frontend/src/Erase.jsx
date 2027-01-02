import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";
import FullErase from "./FullErase.jsx";

const CATS = [
  ["history", "History"],
  ["cookies", "Cookies"],
  ["cache", "Cache"],
];
const size = (b) =>
  b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : b >= 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.round(b / 1e3)} KB`;

export function JobPanel({ job, onUpdate, setNotice }) {
  const [backup, setBackup] = useState("");
  const [ack, setAck] = useState(false);
  const [phrase, setPhrase] = useState("");
  const [busy, setBusy] = useState(false);
  const s = job.summary;
  const lastDry = [...job.runs].reverse().find((r) => r.dry_run);
  const finished = job.status !== "previewed";

  const go = async (body) => {
    setBusy(true);
    setNotice(null);
    try {
      onUpdate(await api.runErase(job.id, body));
    } catch (e) {
      setNotice({ kind: "error", text: e.message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="job">
      <h3>
        Preview #{job.id} <span className={`tag ${job.status}`}>{job.status}</span>
      </h3>
      {s.warnings?.map((w) => (
        <p key={w} className="notice warn">
          {w}
        </p>
      ))}
      <table>
        <thead>
          <tr>
            <th>Where</th>
            <th>What</th>
            <th className="num">Files</th>
            <th className="num">Size</th>
          </tr>
        </thead>
        <tbody>
          {s.groups.length === 0 && (
            <tr>
              <td colSpan={4} className="muted">
                Nothing to erase.
              </td>
            </tr>
          )}
          {s.groups.map((g) => (
            <tr key={`${g.label}-${g.category}`}>
              <td>{g.label}</td>
              <td>{g.category.replace("_", " ")}</td>
              <td className="num">{g.files}</td>
              <td className="num">{size(g.bytes)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {s.fields && Object.keys(s.fields).length > 0 && (
        <p className="small">
          Fields to remove:{" "}
          {Object.entries(s.fields)
            .map(([f, k]) => `${f} (${k.join(", ")})`)
            .join("; ")}
        </p>
      )}
      {s.problems?.length > 0 && <p className="notice warn small">{s.problems.join(" ")}</p>}
      {s.firefox_history_steps?.length > 0 && (
        <div className="notice warn small">
          Firefox keeps history and bookmarks together, so VanishTrace does not delete its history
          file. Clear history in Firefox:
          <ol>
            {s.firefox_history_steps.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ol>
        </div>
      )}
      <details className="small">
        <summary>Show {job.items.length} paths</summary>
        <pre>{job.items.map((i) => `${i.kind === "file" ? "file " : "empty"}  ${i.path}`).join("\n")}</pre>
      </details>

      {!finished && s.files > 0 && (
        <>
          <div className="row">
            <button className="secondary" disabled={busy} onClick={() => go({ dry_run: true })}>
              Dry run
            </button>
            {lastDry && (
              <span className="muted small">
                Dry run: {lastDry.would_delete_files} files would change. Nothing was changed.
              </span>
            )}
          </div>
          <fieldset className="confirm">
            <legend>Erase for real</legend>
            <label className="inline">
              <input type="radio" name={`b${job.id}`} checked={backup === "copy"} onChange={() => setBackup("copy")} />
              Copy these files to VanishTrace's backup folder first
            </label>
            <label className="inline">
              <input type="radio" name={`b${job.id}`} checked={backup === "skip"} onChange={() => setBackup("skip")} />
              No backup
            </label>
            {backup === "skip" && (
              <label className="inline">
                <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />I
                have a backup or do not need one
              </label>
            )}
            <label>
              Type <code>{job.confirm_phrase}</code> to confirm
              <input value={phrase} onChange={(e) => setPhrase(e.target.value)} />
            </label>
            <button
              className="danger-solid"
              disabled={busy || phrase !== job.confirm_phrase || !backup || (backup === "skip" && !ack)}
              onClick={() =>
                go({ dry_run: false, confirm_text: phrase, backup, backup_acknowledged: ack })
              }
            >
              Erase
            </button>
            <p className="muted small">The preview expires at {new Date(job.expires_at).toLocaleTimeString()}.</p>
          </fieldset>
        </>
      )}

      {job.result && (
        <div className={`notice ${job.result.ok ? "ok" : "warn"}`}>
          <strong>{job.result.ok ? "Done and checked." : "Finished with problems."}</strong>{" "}
          {job.kind === "local"
            ? `${job.result.changed} files deleted (${size(job.result.deleted_bytes)}). ` +
              `${job.result.failed} could not be deleted (in use or no permission). ` +
              `${job.result.remaining} still present after the check. ` +
              `${job.result.skipped_links} links skipped.` +
              (job.result.overwritten ? ` ${job.result.overwritten} overwritten first.` : "")
            : `${job.result.changed} files cleaned and checked. ` +
              `${job.result.still_has_metadata} still have metadata. ${job.result.failed} failed.`}
          <div className="small">{job.result.note}</div>
          {job.details?.backup_folder && (
            <div className="small mono">Backup: {job.details.backup_folder}</div>
          )}
        </div>
      )}
    </div>
  );
}

function CleanPc({ setNotice }) {
  const [status, setStatus] = useState(null);
  const [picked, setPicked] = useState({});
  const [temp, setTemp] = useState(false);
  const [job, setJob] = useState(null);

  useEffect(() => {
    api.eraseLocal().then(setStatus).catch((e) => setNotice({ kind: "error", text: e.message }));
  }, [setNotice]);

  const toggle = (label, cat) =>
    setPicked((p) => {
      const cur = new Set(p[label] || []);
      cur.has(cat) ? cur.delete(cat) : cur.add(cat);
      return { ...p, [label]: [...cur] };
    });

  const preview = async () => {
    setNotice(null);
    try {
      const selections = Object.entries(picked)
        .filter(([, c]) => c.length)
        .map(([profile, categories]) => ({ profile, categories }));
      setJob(await api.previewLocal(selections, temp));
    } catch (e) {
      setNotice({ kind: "error", text: e.message });
    }
  };

  if (!status)
    return (
      <section className="panel">
        <h2>Clean this PC</h2>
        <p className="muted" role="status">
          Looking for browser profiles…
        </p>
      </section>
    );
  return (
    <section className="panel">
      <h2>Clean this PC</h2>
      <p className="muted">
        Deletes browser history, cookies and cache, and temp files older than a day. Bookmarks,
        saved passwords and settings are never touched. Every run starts as a dry run.
      </p>
      <table>
        <thead>
          <tr>
            <th>Browser profile</th>
            {CATS.map(([, l]) => (
              <th key={l}>{l}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {status.profiles.length === 0 && (
            <tr>
              <td colSpan={4} className="muted">
                No Chrome, Edge or Firefox profiles found.
              </td>
            </tr>
          )}
          {status.profiles.map((p) => (
            <tr key={p.label}>
              <td>
                {p.label}
                {status.running.includes(p.browser) && <span className="tag pending">open</span>}
              </td>
              {CATS.map(([c]) => (
                <td key={c}>
                  <input
                    type="checkbox"
                    aria-label={`${p.label} ${c}`}
                    checked={(picked[p.label] || []).includes(c)}
                    onChange={() => toggle(p.label, c)}
                  />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <label className="inline">
        <input type="checkbox" checked={temp} onChange={(e) => setTemp(e.target.checked)} />
        Temp files older than 24 hours in <span className="mono">{status.temp_folder}</span>
      </label>
      <div className="row">
        <button onClick={preview}>Preview</button>
      </div>
      {job && <JobPanel job={job} onUpdate={setJob} setNotice={setNotice} />}
    </section>
  );
}

function StripMetadata({ setNotice }) {
  const [findings, setFindings] = useState([]);
  const [picked, setPicked] = useState(new Set());
  const [paths, setPaths] = useState("");
  const [job, setJob] = useState(null);

  useEffect(() => {
    (async () => {
      const scans = await api.scans();
      const out = [];
      for (const s of scans.filter((x) => x.mode === "self" && x.status !== "running")) {
        const d = await api.scan(s.id);
        for (const f of d.findings)
          if (f.type === "file_metadata" && f.status !== "erased" && !out.some((o) => o.value === f.value))
            out.push(f);
      }
      setFindings(out);
    })().catch((e) => setNotice({ kind: "error", text: e.message }));
  }, [setNotice, job?.status]);

  const preview = async () => {
    setNotice(null);
    try {
      const filePaths = paths.split(/\r?\n/).map((x) => x.trim()).filter(Boolean);
      setJob(await api.previewMetadata([...picked], filePaths));
    } catch (e) {
      setNotice({ kind: "error", text: e.message });
    }
  };

  return (
    <section className="panel">
      <h2>Remove file metadata</h2>
      <p className="muted">
        Removes author, camera, serial number and GPS data. JPEG and PNG images are not
        re-compressed. Each file is read again afterwards to check the data is gone.
      </p>
      {findings.length > 0 && (
        <table>
          <tbody>
            {findings.map((f) => (
              <tr key={f.id}>
                <td>
                  <input
                    type="checkbox"
                    aria-label={f.value}
                    checked={picked.has(f.id)}
                    onChange={() =>
                      setPicked((p) => {
                        const n = new Set(p);
                        n.has(f.id) ? n.delete(f.id) : n.add(f.id);
                        return n;
                      })
                    }
                  />
                </td>
                <td>{f.value}</td>
                <td className="mono small">{f.detail.path}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <label>
        Other files, one full path per line
        <textarea rows={2} value={paths} onChange={(e) => setPaths(e.target.value)} />
      </label>
      <div className="row">
        <button onClick={preview}>Preview</button>
      </div>
      {job && <JobPanel job={job} onUpdate={setJob} setNotice={setNotice} />}
    </section>
  );
}

function Accounts({ setNotice }) {
  const [data, setData] = useState(null);
  const load = useCallback(
    () => api.eraseAccounts().then(setData).catch((e) => setNotice({ kind: "error", text: e.message })),
    [setNotice],
  );
  useEffect(() => {
    load();
  }, [load]);
  if (!data) return null;

  const tick = async (fid, step, done) => {
    try {
      await api.accountStep(fid, step, done);
      load();
    } catch (e) {
      setNotice({ kind: "error", text: e.message });
    }
  };

  return (
    <section className="panel">
      <h2>Delete accounts</h2>
      <p className="muted">
        Accounts found in your mailbox, and username matches you marked as yours. VanishTrace
        does not sign in to sites. Tick the steps as you do them. When all required steps are
        ticked the account shows as <span className="tag pending">pending</span>; it only becomes
        erased after a later re-scan checks it.
      </p>
      <details className="small">
        <summary>What each step means</summary>
        <dl className="detail">
          {data.steps.map((s) => (
            <div key={s.id}>
              <dt>{s.title}</dt>
              <dd>{s.help}</dd>
            </div>
          ))}
        </dl>
      </details>
      <table>
        <thead>
          <tr>
            <th>Account</th>
            <th>Risk</th>
            {data.steps.map((s) => (
              <th key={s.id}>{s.title.replace(" (optional)", "*")}</th>
            ))}
            <th>Status</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {data.accounts.length === 0 && (
            <tr>
              <td colSpan={data.steps.length + 4} className="muted">
                No accounts yet. Scan an .mbox export, or mark username matches as yours.
              </td>
            </tr>
          )}
          {data.accounts.map((a) => (
            <tr key={a.finding_id}>
              <td>
                {a.site}
                {a.is_mock && <span className="tag dev">mock</span>}
              </td>
              <td>{a.risk ?? "—"}</td>
              {data.steps.map((s) => (
                <td key={s.id}>
                  <input
                    type="checkbox"
                    aria-label={`${a.site} ${s.title}`}
                    checked={Boolean(a.steps_done[s.id])}
                    onChange={(e) => tick(a.finding_id, s.id, e.target.checked)}
                  />
                </td>
              ))}
              <td>
                <span className={`tag ${a.status}`}>{a.status}</span>
              </td>
              <td>
                <a href={a.search_url} target="_blank" rel="noopener noreferrer">
                  Find delete page
                </a>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">* optional</p>
    </section>
  );
}

function Guides({ setNotice }) {
  const [g, setG] = useState(null);
  const load = useCallback(
    () => api.guides().then(setG).catch((e) => setNotice({ kind: "error", text: e.message })),
    [setNotice],
  );
  useEffect(() => {
    load();
  }, [load]);
  if (!g) return null;
  return (
    <>
      <section className="panel">
        <h2>Remove results from Google</h2>
        <div className="guides">
          {g.google.map((x) => (
            <div key={x.id} className="guide">
              <h3>{x.title}</h3>
              <p className="muted small">Use when: {x.when}</p>
              <ol className="small">
                {x.steps.map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ol>
              <p className="small">
                {x.links.map((l) => (
                  <a key={l.url} href={l.url} target="_blank" rel="noopener noreferrer" className="linkbtn">
                    {l.label}
                  </a>
                ))}
              </p>
              <p className="muted small">{x.note}</p>
            </div>
          ))}
        </div>
      </section>
      <section className="panel">
        <h2>Secure what stays</h2>
        <table>
          <tbody>
            {g.security.map((i) => (
              <tr key={i.id}>
                <td>
                  <input
                    type="checkbox"
                    aria-label={i.title}
                    checked={Boolean(i.done_at)}
                    onChange={async (e) => {
                      await api.securityStep(i.id, e.target.checked);
                      load();
                    }}
                  />
                </td>
                <td>
                  <strong>{i.title}</strong>
                  <div className="muted small">{i.help}</div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  );
}

export default function Erase({ setNotice, onWiped }) {
  const [mode, setMode] = useState("vanish");
  return (
    <>
      <div className="subtabs">
        <button className={mode === "vanish" ? "tab on" : "tab"} onClick={() => setMode("vanish")}>
          Vanish Erase
        </button>
        <button className={mode === "full" ? "tab on" : "tab"} onClick={() => setMode("full")}>
          Full Erase
        </button>
      </div>
      {mode === "full" ? <FullErase setNotice={setNotice} onWiped={onWiped} /> : <VanishErase setNotice={setNotice} />}
    </>
  );
}

function VanishErase({ setNotice }) {
  return (
    <>
      <p className="notice warn">
        Vanish Erase works only on your own device and your own accounts. Every action starts with a
        preview and a dry run; nothing is deleted until you type the confirmation.
      </p>
      <CleanPc setNotice={setNotice} />
      <StripMetadata setNotice={setNotice} />
      <Accounts setNotice={setNotice} />
      <Guides setNotice={setNotice} />
    </>
  );
}
