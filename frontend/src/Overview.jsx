import { useEffect, useState } from "react";
import { api } from "./api.js";
import { typeLabel } from "./labels.js";
import { RiskBadge } from "./Risk.jsx";

const fmt = (iso) => (iso ? new Date(iso).toLocaleString() : "—");

// Start page: where things stand and what to do next. It only reads what the other screens
// already store, and uses the scan's own risk summary, which leaves mock findings out.
export default function Overview({ setTab, openScan, askAssistant, setNotice }) {
  const [data, setData] = useState(null);

  useEffect(() => {
    let stop = false;
    (async () => {
      const [scans, schedules] = await Promise.all([api.scans(), api.schedules()]);
      const latest = scans.filter((s) => s.mode === "self").sort((a, b) => b.id - a.id)[0];
      const scan = latest ? await api.scan(latest.id) : null;
      if (!stop) setData({ scan, schedules: schedules.schedules });
    })().catch((e) => setNotice({ kind: "error", text: e.message }));
    return () => {
      stop = true;
    };
  }, [setNotice]);

  if (!data) return <p className="muted">Loading…</p>;
  const { scan, schedules } = data;

  if (!scan) {
    return (
      <section className="panel empty">
        <h2>Start with a scan</h2>
        <p className="muted">
          VanishTrace looks for your verified email and the usernames you list, scores what it finds,
          and then helps you remove it.
        </p>
        <button onClick={() => setTab("scan")}>Set up a scan</button>
      </section>
    );
  }

  const open = scan.findings.filter((f) => f.confirmation !== "rejected" && f.status !== "erased");
  const top = [...open].sort((a, b) => (b.risk ?? -1) - (a.risk ?? -1)).slice(0, 5);
  const unconfirmed = scan.findings.filter((f) => f.confirmation === "unconfirmed").length;
  const erased = scan.findings.filter((f) => f.status === "erased" && !f.is_mock).length;
  const levels = scan.risk_summary?.levels ?? { high: 0, medium: 0, low: 0 };
  const mock = scan.risk_summary?.excluded_mock ?? 0;
  const scheduled = schedules.some(
    (s) => s.scan_id === (scan.rescan_of || scan.id) && !s.paused,
  );
  const show = () => openScan(scan.id);

  const steps = [
    unconfirmed > 0 && {
      title: `Review ${unconfirmed} username match${unconfirmed === 1 ? "" : "es"}`,
      help: "Say which accounts are yours, so they are scored and can be worked through.",
      label: "Review",
      go: show,
    },
    open.length > 0 && {
      title: "Remove what you can",
      help: "Clean this PC, strip file metadata and work through account deletion.",
      label: "Open Erase",
      go: () => setTab("erase"),
    },
    !scheduled && {
      title: "Schedule a re-scan",
      help: "Checks again every few days, and shows anything that has come back.",
      label: "Set up",
      go: show,
    },
    {
      title: "Ask the assistant",
      help: "Get a finding or a next step explained by the model on this computer.",
      label: "Ask",
      go: () => askAssistant("What should I remove first?"),
    },
  ].filter(Boolean);

  return (
    <>
      <div className="stats">
        {[
          ["High risk", levels.high, "high"],
          ["Medium risk", levels.medium, "medium"],
          ["Low risk", levels.low, "low"],
          ["To review", unconfirmed, ""],
          ["Verified erased", erased, "good"],
        ].map(([label, n, kind]) => (
          <div key={label} className={`stat ${n > 0 ? kind : ""}`}>
            <span>{label}</span>
            <strong>{n}</strong>
          </div>
        ))}
      </div>
      <p className="muted small">
        From scan #{scan.id}, {fmt(scan.created_at)}.
        {mock > 0 && ` ${mock} mock findings are not counted in the risk numbers.`}
      </p>

      <div className="cols">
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
                  <span className="muted small">{typeLabel(f.type)}</span>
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
    </>
  );
}
