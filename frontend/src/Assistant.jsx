import { useEffect, useRef, useState } from "react";
import { api } from "./api.js";

const TOOL_LABELS = {
  start_scan: "a scan (existing scope only)",
  check_topic: "your stored findings",
  list_scans: "your scans",
  get_findings: "findings",
  explain_finding: "a finding's details",
  get_report: "the report",
  get_guide: "a guide",
  draft_erasure_request: "a draft letter",
  propose_action: "a suggestion",
};

const STARTERS = [
  "What should I remove first?",
  "Explain my highest-risk finding in simple words.",
  "Should I use Vanish Erase or Full Erase?",
  "How do I factory reset an Android phone?",
];

export default function Assistant({ setTab, setNotice }) {
  const [status, setStatus] = useState(null);
  const [style, setStyle] = useState("simple");
  const [useCloud, setUseCloud] = useState(false);
  const [showNotice, setShowNotice] = useState(false);
  const [understood, setUnderstood] = useState(false);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef(null);

  useEffect(() => {
    api.assistantStatus().then(setStatus).catch((e) => setNotice({ kind: "error", text: e.message }));
  }, [setNotice]);
  useEffect(() => {
    // Braces matter: newer browsers return a Promise from scrollIntoView, and React would
    // try to call whatever an effect returns as its cleanup.
    end.current?.scrollIntoView({ block: "end" });
  }, [messages]);

  const send = async (text) => {
    const q = text.trim();
    if (!q || busy) return;
    const history = messages.map((m) => ({ role: m.role, content: m.content }));
    setMessages((m) => [...m, { role: "user", content: q }]);
    setInput("");
    setBusy(true);
    try {
      const r = await api.assistantChat(q, history, style, useCloud);
      setMessages((m) => [
        ...m,
        { role: "assistant", content: r.reply, guard: r.guard_note, proposals: r.proposals, tools: r.tools_used, refused: r.refused, cloud: r.cloud },
      ]);
    } catch (e) {
      setMessages((m) => [...m, { role: "assistant", content: e.message, error: true }]);
    } finally {
      setBusy(false);
    }
  };

  if (!status) return null;
  const canChat = status.available || (useCloud && status.cloud?.enabled);
  return (
    <section className="panel assistant">
      <h2>
        Assistant{" "}
        {status.available ? (
          <span className="tag active">local model: {status.model}</span>
        ) : (
          <span className="tag pending">not available</span>
        )}
      </h2>
      <p className="muted small">
        Runs on a model on this computer through Ollama; your findings do not leave this PC
        unless you switch on the cloud model below. It can read your results, re-run an existing
        scan when you ask, and suggest actions. It cannot erase or send anything: every
        suggestion opens the normal screen, where you confirm. It can be wrong, so check what it
        says.
      </p>
      {!status.available && <p className="notice warn">{status.error}</p>}

      <CloudSetting
        cloud={status.cloud}
        useCloud={useCloud}
        setUseCloud={setUseCloud}
        showNotice={showNotice}
        setShowNotice={setShowNotice}
        understood={understood}
        setUnderstood={setUnderstood}
        onChange={(cloud) => {
          setStatus({ ...status, cloud });
          if (!cloud.enabled) setUseCloud(false);
          setShowNotice(false);
          setUnderstood(false);
        }}
        setNotice={setNotice}
      />

      <div className="row">
        <label className="inline">
          <input type="radio" checked={style === "simple"} onChange={() => setStyle("simple")} />
          Simple language
        </label>
        <label className="inline">
          <input type="radio" checked={style === "technical"} onChange={() => setStyle("technical")} />
          Technical
        </label>
      </div>

      <div className="chat">
        {messages.length === 0 && (
          <div className="starters">
            {STARTERS.map((s) => (
              <button key={s} className="secondary" disabled={!canChat} onClick={() => send(s)}>
                {s}
              </button>
            ))}
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={`msg ${m.role}${m.error ? " error" : ""}`}>
            {/* Plain text only: model output is never rendered as HTML or links. */}
            {m.cloud && <span className="tag pending">answered by the cloud model (redacted)</span>}
            <div className="text">{m.content}</div>
            {m.guard && <div className="notice warn small">{m.guard}</div>}
            {m.refused?.length > 0 && (
              <div className="muted small">
                Refused (not allowed for the assistant): {m.refused.join(", ")}
              </div>
            )}
            {m.proposals?.map((p) => (
              <div key={p.id} className="proposal">
                <span>
                  Assistant suggestion: <strong>{p.label}</strong>
                  {p.finding_id && ` (finding #${p.finding_id})`}
                  {p.reason && <span className="muted"> — {p.reason}</span>}
                  <div className="muted small">
                    Check it yourself first: the assistant can be misled by text in scanned emails or
                    pages. Nothing happens until you confirm in the screen it opens.
                  </div>
                  {["delete_files", "clean_browser"].includes(p.action) && (
                    <div className="notice warn small">
                      This suggestion deletes data if you go through with it. Only continue if you asked
                      for this yourself.
                    </div>
                  )}
                </span>
                <button className="secondary" onClick={() => setTab(p.screen)}>
                  Open {p.screen === "erase" ? "Erase" : "Findings"}
                </button>
              </div>
            ))}
            {m.tools?.length > 0 && (
              <div className="muted small">
                Looked at: {[...new Set(m.tools.filter((t) => t.ok).map((t) => TOOL_LABELS[t.tool] || t.tool))].join(", ") || "nothing"}
              </div>
            )}
          </div>
        ))}
        {busy && <div className="msg assistant muted">Thinking on the local model…</div>}
        <div ref={end} />
      </div>

      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          send(input);
        }}
      >
        <input
          placeholder={canChat ? "Ask about your findings, scores or how to remove something" : "Start Ollama to use the assistant"}
          value={input}
          maxLength={4000}
          disabled={!canChat || busy}
          onChange={(e) => setInput(e.target.value)}
        />
        <button disabled={!canChat || busy || !input.trim()}>Send</button>
      </form>
    </section>
  );
}

function CloudSetting({ cloud, useCloud, setUseCloud, showNotice, setShowNotice, understood, setUnderstood, onChange, setNotice }) {
  if (!cloud) return null;
  const save = async (enabled) => {
    try {
      onChange(await api.assistantCloud(enabled, enabled ? cloud.notice_version : null));
    } catch (e) {
      setNotice({ kind: "error", text: e.message });
    }
  };
  return (
    <div className="cloud-box">
      <strong>Cloud model</strong>{" "}
      {cloud.enabled ? <span className="tag pending">on</span> : <span className="tag skipped">off</span>}
      <span className="muted small"> · {cloud.provider}</span>
      {!cloud.configured && (
        <p className="muted small">
          Not set up: create an API key at ollama.com and set VT_OLLAMA_API_KEY (or store it in the OS
          keyring), then restart VanishTrace.
        </p>
      )}
      {cloud.configured && !cloud.enabled && !showNotice && (
        <div className="row">
          <button className="secondary" onClick={() => setShowNotice(true)}>
            Read what is sent, then switch on
          </button>
        </div>
      )}
      {showNotice && !cloud.enabled && (
        <div className="notice warn small">
          <p>{cloud.notice}</p>
          <label className="inline">
            <input type="checkbox" checked={understood} onChange={(e) => setUnderstood(e.target.checked)} />I
            understand what is sent
          </label>
          <div className="row">
            <button disabled={!understood} onClick={() => save(true)}>
              Switch the cloud model on
            </button>
            <button className="secondary" onClick={() => setShowNotice(false)}>
              Cancel
            </button>
          </div>
        </div>
      )}
      {cloud.enabled && (
        <div className="row">
          <label className="inline">
            <input type="checkbox" checked={useCloud} onChange={(e) => setUseCloud(e.target.checked)} />
            Use the cloud model for this chat (personal details are replaced before sending)
          </label>
          <button className="secondary" onClick={() => save(false)}>
            Switch off
          </button>
        </div>
      )}
    </div>
  );
}

