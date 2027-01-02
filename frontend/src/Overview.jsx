import { useEffect, useState } from "react";
import { api } from "./api.js";
import Icon from "./Icons.jsx";
import { sourceLabel, typeLabel } from "./labels.js";
import { RiskBadge, RiskPanel } from "./Risk.jsx";

const when = (iso) =>
  new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });

const EVENTS = {
  login_verified: ["lock", "Signed in"],
  scan_authorized: ["scan", "Scan allowed"],
  scan_finished: ["check", "Scan finished"],
  assistant_answered: ["assistant", "Assistant answered"],
  assistant_instant_answer: ["assistant", "Instant answer given"],
  finding_confirmation: ["findings", "Match reviewed"],
  email_setup_saved: ["settings", "Email settings saved"],
};

const STATES = [
  ["found", "Still there", "eye"],
  ["pending", "Waiting for a check", "clock"],
  ["erased", "Verified erased", "check"],
  ["cannot_remove", "Cannot be removed", "lock"],
];

// Start page: where things stand and what to do next. Read only.
export default function Overview({ setTab, openScan, askAssistant, setNotice }) {
  const [data, setData] = useState(null);

  useEffect(() => {
    let stop = false;
    (async () => {
      const [scans, schedules, audit] = await Promise.all([api.scans(), api.schedules(), api.audit()]);
      const latest = scans.filter((s) => s.mode === "self").sort((a, b) => b.id - a.id)[0];
      const scan = latest ? await api.scan(latest.id) : null;
      if (!stop) setData({ scan, schedules: schedules.schedules, audit });
    })().catch((e) => setNotice({ kind: "error", text: e.message }));
    return () => {
      stop = true;
    };
  }, [setNotice]);

  if (!data) return <p className="muted">Loading…</p>;
  const { scan, schedules, audit } = data;

  if (!scan) {
    return (
      <section className="panel empty">
        <span className="bigicon">
          <Icon name="scan" size={34} />
        </span>
        <h2>Start with a scan</h2>
        <p className="muted">
          VanishTrace looks for your verified email and the usernames you list, scores what it finds,
          and then helps you remove it.
        </p>
        <button onClick={() => setTab("scan")}>Set up a scan</button>
      </section>
    );
  }

  const kept = scan.findings.filter((f) => f.confirmation !== "rejected");
  const open = kept.filter((f) => f.status !== "erased");
  const top = [...open].sort((a, b) => (b.risk ?? -1) - (a.risk ?? -1)).slice(0, 5);
  const unconfirmed = kept.filter((f) => f.confirmation === "unconfirmed").length;
  const scheduled = schedules.find((s) => s.scan_id === (scan.rescan_of || scan.id) && !s.paused);
  const show = () => openScan(scan.id);
  const sources = scan.sources
    .map((s) => ({ ...s, n: kept.filter((f) => f.source === s.source).length }))
    .sort((a, b) => b.n - a.n);
  const most = Math.max(1, ...sources.map((s) => s.n));
  const count = (k) => kept.filter((f) => f.status === k).length;

  const steps = [
    unconfirmed > 0 && {
      icon: "consent",
      title: `Review ${unconfirmed} username match${unconfirmed === 1 ? "" : "es"}`,
      help: "Say which accounts are yours, so they are scored fully.",
      label: "Review",
      go: show,
    },
    open.length > 0 && {
      icon: "erase",
      title: "Remove what you can",
      help: "Clean this PC, strip file metadata, delete old accounts.",
      label: "Open Erase",
      go: () => setTab("erase"),
    },
    !scheduled && {
      icon: "clock",
      title: "Schedule a re-scan",
      help: "Shows anything that has come back.",
      label: "Set up",
      go: show,
    },
    {
      icon: "assistant",
      title: "Not sure where to start?",
      help: "Get the most important step explained.",
      label: "Ask",
      go: () => askAssistant("What should I remove first?"),
    },
  ].filter(Boolean);

  return (
    <>
      <RiskPanel scan={scan} />
      <div className="states">
        {STATES.map(([k, label, icon]) => (
          <div key={k} className={`state ${k} ${count(k) ? "" : "zero"}`}>
            <span className="chip">
              <Icon name={icon} />
            </span>
            <div>
              <strong>{count(k)}</strong>
              <span>{label}</span>
            </div>
          </div>
        ))}
      </div>

      <div className="cols wide-left">
        <section className="panel">
          <h2>
            Highest-risk findings
            <button className="secondary right" onClick={show}>
              See all {scan.findings.length}
            </button>
          </h2>
          {top.length === 0 && <p className="muted">Nothing open from this scan.</p>}
          <ul className="toplist">
            {top.map((f) => (
              <li key={f.id}>
                <RiskBadge risk={f.risk} level={f.risk_level} />
                <div>
                  <div className="break">{f.value}</div>
                  <span className="muted small">
                    {typeLabel(f.type)} · {sourceLabel(f.source)}
                  </span>
                </div>
                {f.is_mock && <span className="tag dev">mock</span>}
              </li>
            ))}
          </ul>
        </section>
        <section className="panel">
          <h2>Next steps</h2>
          <ul className="nextlist">
            {steps.map((s) => (
              <li key={s.title}>
                <span className="chip">
                  <Icon name={s.icon} />
                </span>
                <div>
                  <strong>{s.title}</strong>
                  <div className="muted small">{s.help}</div>
                </div>
                <button className="secondary" onClick={s.go}>
                  {s.label}
                </button>
              </li>
            ))}
          </ul>
        </section>
      </div>

      <div className="cols">
        <section className="panel">
          <h2>Where it was found</h2>
          <ul className="bars">
            {sources.map((s) => (
              <li key={s.source} title={`${sourceLabel(s.source)}: ${s.n} findings (${s.status})`}>
                <span>{sourceLabel(s.source)}</span>
                <span className="track">
                  {s.n > 0 && <span className="fill" style={{ width: `${(s.n / most) * 100}%` }} />}
                </span>
                <span className="n">{s.status === "done" ? s.n : <span className="muted">{s.status}</span>}</span>
              </li>
            ))}
          </ul>
          <p className="muted small">Only sources that ran are checked. Other sites may still hold data.</p>
        </section>
        <section className="panel">
          <h2>
            Recent activity
            <button className="secondary right" onClick={() => setTab("audit")}>
              Audit log
            </button>
          </h2>
          <ul className="activity">
            {audit.entries
              .filter((e) => EVENTS[e.event])
              .slice(0, 5)
              .map((e) => (
                <li key={e.id}>
                  <Icon name={EVENTS[e.event][0]} size={16} />
                  <span>{EVENTS[e.event][1]}</span>
                  <span className="muted small">{when(e.ts)}</span>
                </li>
              ))}
          </ul>
          <p className="muted small">
            {audit.chain_ok ? "Log check passed: no entry was changed." : "Log check failed. Open the audit log."}
          </p>
        </section>
      </div>
    </>
  );
}
