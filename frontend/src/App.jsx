import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";
import Assistant from "./Assistant.jsx";
import DesktopSettings from "./DesktopSettings.jsx";
import Devices from "./Devices.jsx";
import Domains from "./Domains.jsx";
import EmailSetup from "./EmailSetup.jsx";
import Erase from "./Erase.jsx";
import Findings from "./Findings.jsx";
import Icon from "./Icons.jsx";
import Overview from "./Overview.jsx";
import Report from "./Report.jsx";

const fmt = (iso) => (iso ? new Date(iso).toLocaleString() : "—");

// Sidebar: [id, label, page description], grouped by what the user is trying to do.
const NAV = [
  ["", [
    ["overview", "Overview", "Where your digital footprint stands, and what to do next."],
    ["assistant", "Assistant", "Ask about your findings and how to remove them."],
  ]],
  ["Find", [
    ["scan", "Scan", "Look for traces of your verified email and usernames."],
    ["findings", "Findings", "What each scan found, scored by risk."],
    ["domains", "Domains", "Check what a domain you own shows to the public."],
  ]],
  ["Remove", [
    ["erase", "Erase", "Every action starts with a preview and a dry run."],
    ["devices", "Devices", "Secure or sign out your own phones and computers."],
  ]],
  ["Verify", [["report", "Report", "Before and after, and what could not be removed."]]],
  ["Manage", [
    ["consent", "Consent", "Permission from other people before you scan for them."],
    ["audit", "Audit log", "A tamper-evident record of what was done."],
    ["settings", "Settings", "Notifications, running in the background, and email."],
  ]],
];
const PAGES = Object.fromEntries(NAV.flatMap(([, items]) => items.map((i) => [i[0], i])));

function Notice({ notice }) {
  if (!notice) return null;
  return (
    <div className={`notice ${notice.kind}`} role="status">
      {notice.reason && <code>{notice.reason}</code>} {notice.text}
    </div>
  );
}

function Logo({ size = 24 }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} aria-hidden="true">
      <path d="M12 2 4 5v6c0 5.2 3.4 9.3 8 11 4.6-1.7 8-5.8 8-11V5z" fill="#3b6fb5" />
      <circle cx="8.5" cy="12" r="1.9" fill="#fff" />
      <circle cx="12.7" cy="12" r="1.5" fill="#fff" opacity=".65" />
      <circle cx="16" cy="12" r="1.1" fill="#fff" opacity=".35" />
    </svg>
  );
}

function SignIn({ onSignedIn, devMode }) {
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [notice, setNotice] = useState(null);
  const [busy, setBusy] = useState(false);

  const run = async (fn) => {
    setBusy(true);
    setNotice(null);
    try {
      await fn();
    } catch (e) {
      setNotice({ kind: "error", text: e.message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel narrow">
      <h2>Verify your identity</h2>
      <p className="muted">
        VanishTrace runs no scan until you prove you own an email address. A 6-digit code is
        sent to it{devMode ? " (dev mode: written to data/outbox instead)" : ""}.
      </p>
      {!sent ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              await api.requestCode(email);
              setSent(true);
              setNotice({ kind: "ok", text: `Code sent to ${email}.` });
            });
          }}
        >
          <label>
            Email
            <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <button disabled={busy}>Send code</button>
        </form>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => onSignedIn(await api.verify(email, code)));
          }}
        >
          <label>
            Code sent to {email}
            <input
              autoFocus
              inputMode="numeric"
              pattern="\d{6}"
              maxLength={6}
              required
              value={code}
              onChange={(e) => setCode(e.target.value.trim())}
            />
          </label>
          <div className="row">
            <button disabled={busy}>Verify</button>
            <button type="button" className="secondary" onClick={() => setSent(false)}>
              Change email
            </button>
          </div>
        </form>
      )}
      <Notice notice={notice} />
    </section>
  );
}

function SelfScan({ me, onScan }) {
  const [usernames, setUsernames] = useState("");
  const [mbox, setMbox] = useState("");
  const [files, setFiles] = useState("");
  const lines = (t) =>
    t
      .split(/\r?\n/)
      .map((x) => x.trim())
      .filter(Boolean);
  return (
    <section className="panel">
      <h2>Self scan</h2>
      <p className="muted">
        Scope: your verified email <strong>{me.email}</strong> and the usernames you list. Network
        sources: Have I Been Pwned, GitHub, Maigret. Local sources read only files you name here.
      </p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onScan({
            mode: "self",
            usernames: splitNames(usernames),
            mbox_paths: lines(mbox),
            file_paths: lines(files),
          });
        }}
      >
        <label>
          Usernames (comma separated, optional)
          <input value={usernames} onChange={(e) => setUsernames(e.target.value)} />
        </label>
        <label>
          Mailbox export (.mbox), full path, optional
          <input
            placeholder="C:\Users\you\Downloads\All mail.mbox"
            value={mbox}
            onChange={(e) => setMbox(e.target.value)}
          />
        </label>
        <label>
          Files to check for metadata, one full path per line, optional (jpg, png, tiff, webp,
          pdf, docx, xlsx, pptx)
          <textarea rows={3} value={files} onChange={(e) => setFiles(e.target.value)} />
        </label>
        <button>Start self scan</button>
      </form>
    </section>
  );
}

const splitNames = (text) =>
  text
    .split(/[\s,]+/)
    .map((s) => s.trim())
    .filter(Boolean);

function Consents({ consents, reload, onScan, setNotice, consentDays }) {
  const [email, setEmail] = useState("");
  const [names, setNames] = useState("");
  const [codes, setCodes] = useState({});
  const [preview, setPreview] = useState(null);

  const act = async (fn, ok) => {
    setNotice(null);
    try {
      await fn();
      if (ok) setNotice({ kind: "ok", text: ok });
      reload();
    } catch (e) {
      setNotice({ kind: "error", text: e.message, reason: e.reason });
    }
  };

  return (
    <section className="panel">
      <h2>Target consent</h2>
      <p className="muted">
        To check someone else, they must agree. The target receives a code and a plain-English
        list of what will be scanned. Consent lasts {consentDays} days and covers only that
        email and those usernames.
      </p>
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          act(async () => {
            const c = await api.requestConsent(email, splitNames(names));
            setPreview(c);
            setEmail("");
            setNames("");
          }, "Consent request emailed to the target.");
        }}
      >
        <input
          type="email"
          required
          placeholder="Target email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <input
          placeholder="Target usernames, comma separated"
          value={names}
          onChange={(e) => setNames(e.target.value)}
        />
        <button>Request consent</button>
      </form>

      {preview && (
        <details className="scope" open>
          <summary>Sent to {preview.email}</summary>
          <pre>{preview.scope_text}</pre>
        </details>
      )}

      <table>
        <thead>
          <tr>
            <th>ID</th>
            <th>Target</th>
            <th>Usernames</th>
            <th>Status</th>
            <th>Granted</th>
            <th>Expires</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          {consents.length === 0 && (
            <tr>
              <td colSpan={7} className="muted">
                No consent requests.
              </td>
            </tr>
          )}
          {consents.map((c) => (
            <tr key={c.id}>
              <td>{c.id}</td>
              <td>
                {c.email}
                {c.dev_outbox && <span className="tag dev">dev</span>}
              </td>
              <td>{c.usernames.join(", ") || "—"}</td>
              <td>
                <span className={`tag ${c.status}`}>{c.status}</span>
              </td>
              <td>{fmt(c.granted_at)}</td>
              <td>{fmt(c.expires_at)}</td>
              <td className="actions">
                {c.status === "pending" && (
                  <form
                    className="row tight"
                    onSubmit={(e) => {
                      e.preventDefault();
                      act(() => api.confirmConsent(c.id, codes[c.id] || ""), "Consent granted.");
                    }}
                  >
                    <input
                      className="code"
                      placeholder="Code"
                      maxLength={6}
                      value={codes[c.id] || ""}
                      onChange={(e) => setCodes({ ...codes, [c.id]: e.target.value.trim() })}
                    />
                    <button>Confirm</button>
                  </form>
                )}
                <button className="secondary" onClick={() => onScan({ mode: "target", consent_id: c.id })}>
                  Scan
                </button>
                {c.status !== "revoked" && (
                  <button
                    className="secondary danger"
                    onClick={() => act(() => api.revokeConsent(c.id), "Consent revoked.")}
                  >
                    Revoke
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function AuditLog({ audit }) {
  if (!audit) return null;
  return (
    <section className="panel">
      <h2>
        Audit log{" "}
        <span className={`tag ${audit.chain_ok ? "active" : "expired"}`}>
          {audit.chain_ok ? "chain intact" : `chain broken at #${audit.first_bad_id}`}
        </span>
      </h2>
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>Time</th>
            <th>Actor</th>
            <th>Event</th>
            <th>Detail</th>
          </tr>
        </thead>
        <tbody>
          {audit.entries.map((e) => (
            <tr key={e.id}>
              <td>{e.id}</td>
              <td>{fmt(e.ts)}</td>
              <td>{e.actor}</td>
              <td>
                <code>{e.event}</code>
              </td>
              <td className="mono">{JSON.stringify(e.detail)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export default function App() {
  const [status, setStatus] = useState(null);
  const [me, setMe] = useState(null);
  const [tab, setTab] = useState("overview");
  const [consents, setConsents] = useState([]);
  const [audit, setAudit] = useState(null);
  const [selectedScan, setSelectedScan] = useState(null);
  const [wiped, setWiped] = useState(null);
  const [notice, setNotice] = useState(null);
  // The assistant stays mounted once opened, so a chat (and a slow answer) survives a tab change.
  const [theme, setTheme] = useState(document.documentElement.dataset.theme || "dark");
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("vt-theme", theme);
  }, [theme]);
  const [chatOpened, setChatOpened] = useState(false);
  const [question, setQuestion] = useState(null);

  const go = useCallback((id) => {
    if (id === "assistant") setChatOpened(true);
    setNotice(null);
    setTab(id);
    window.scrollTo(0, 0);
  }, []);
  const askAssistant = (text) => {
    setQuestion({ text });
    go("assistant");
  };

  const reload = useCallback(async () => {
    const s = await api.status();
    setStatus(s);
    if (!s.signed_in) {
      setMe(null);
      setChatOpened(false); // the next person to sign in must not see this chat
      setQuestion(null);
      setSelectedScan(null);
      setTab("overview");
      return;
    }
    const [m, c, a] = await Promise.all([api.me(), api.consents(), api.audit()]);
    setMe(m);
    setConsents(c);
    setAudit(a);
  }, []);

  useEffect(() => {
    reload().catch((e) => setNotice({ kind: "error", text: e.message }));
  }, [reload]);

  const onScan = async (body) => {
    setNotice(null);
    try {
      const r = await api.startScan(body);
      setNotice({ kind: "ok", text: `Scan #${r.scan_id} started for ${r.email}.` });
      setSelectedScan(r.scan_id);
      setTab("findings");
    } catch (e) {
      setNotice({ kind: "error", text: `Scan rejected: ${e.message}`, reason: e.reason });
    }
    reload();
  };

  if (wiped || status?.wiped) {
    const w = wiped || {};
    return (
      <main>
        <section className="panel narrow">
          <h2>VanishTrace's data is deleted</h2>
          <p>
            The database, audit log, outbox and backups were removed
            {w.remaining === 0 ? " and checked." : "."}
          </p>
          {w.key && <p className="small">{w.key}</p>}
          {w.note && <p className="muted small">{w.note}</p>}
          <p className="muted small">You can close this window. Restarting the app starts fresh.</p>
        </section>
      </main>
    );
  }

  if (!status) return <div className="loading">Connecting to the local service…</div>;

  const devbar = status.dev_mode && (
    <div className="devbar">
      Dev mode: emails are written to data/outbox and are not sent. Verification in this mode does
      not prove mailbox ownership.
    </div>
  );

  if (!me) {
    return (
      <>
        {devbar}
        <div className="welcome">
        <section className="pitch">
          <div className="brand">
            <Logo size={30} /> VanishTrace
          </div>
          <h1>See what the internet knows about you. Then remove what you can.</h1>
          <ul>
            <li>
              <Icon name="findings" /> Finds breaches, old accounts and public traces
            </li>
            <li>
              <Icon name="erase" /> Every removal starts with a preview and a dry run
            </li>
            <li>
              <Icon name="check" /> Says "erased" only after a new check
            </li>
            <li>
              <Icon name="lock" /> Runs on this computer, with stored findings encrypted
            </li>
          </ul>
        </section>
        <main className="auth">
          <Notice notice={notice} />
          {status.email_configured === false ? (
            <EmailSetup firstRun onSaved={() => reload()} />
          ) : (
            <SignIn devMode={status.dev_mode} onSignedIn={() => reload()} />
          )}
        </main>
        </div>
      </>
    );
  }

  const dev = me.verified_via === "dev_outbox";
  const [, title, about] = PAGES[tab];
  return (
    <div className="shell">
      <aside>
        <div className="brand">
          <Logo /> VanishTrace
        </div>
        <nav aria-label="Main">
          {NAV.map(([group, items]) => (
            <div key={group} className="group">
              {group && <span className="group-name">{group}</span>}
              {items.map(([id, label]) => (
                <button
                  key={id}
                  className={tab === id ? "navlink on" : "navlink"}
                  aria-current={tab === id ? "page" : undefined}
                  onClick={() => go(id)}
                >
                  <Icon name={id} /> {label}
                </button>
              ))}
            </div>
          ))}
        </nav>
        <div className="account">
          <div className="who" title={me.email}>
            {me.email}
          </div>
          <div className="small">{dev ? "Dev verified" : "Verified"} · this computer only</div>
          <button className="theme" onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>
            <Icon name="theme" size={16} /> {theme === "dark" ? "Light theme" : "Dark theme"}
          </button>
          <button
            onClick={async () => {
              await api.logout();
              reload();
            }}
          >
            Sign out
          </button>
        </div>
      </aside>
      <div className="content">
        {devbar}
        <main>
          <div className="page-head">
            <h1>{title}</h1>
            <p className="muted">{about}</p>
          </div>
          <Notice notice={notice} />
          {tab === "overview" && (
            <Overview
              setTab={go}
              openScan={(id) => {
                setSelectedScan(id);
                go("findings");
              }}
              askAssistant={askAssistant}
              setNotice={setNotice}
            />
          )}
          {tab === "scan" && <SelfScan me={me} onScan={onScan} />}
          {tab === "consent" && (
            <Consents
              consents={consents}
              reload={reload}
              onScan={onScan}
              setNotice={setNotice}
              consentDays={status.consent_days}
            />
          )}
          {tab === "findings" && (
            <Findings
              selected={selectedScan}
              setSelected={setSelectedScan}
              setNotice={setNotice}
              askAssistant={askAssistant}
            />
          )}
          {tab === "erase" && <Erase setNotice={setNotice} onWiped={setWiped} />}
          {tab === "report" && <Report setNotice={setNotice} />}
          {chatOpened && (
            <div hidden={tab !== "assistant"}>
              <Assistant setTab={go} setNotice={setNotice} question={question} />
            </div>
          )}
          {tab === "domains" && <Domains setNotice={setNotice} />}
          {tab === "devices" && <Devices setNotice={setNotice} />}
          {tab === "audit" && <AuditLog audit={audit} />}
          {tab === "settings" && (
            <>
              <DesktopSettings />
              <EmailSetup onSaved={() => reload()} />
            </>
          )}
        </main>
      </div>
    </div>
  );
}
