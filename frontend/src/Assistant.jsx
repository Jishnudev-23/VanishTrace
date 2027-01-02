import { useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import RichText from "./RichText.jsx";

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

// The server answers these from the stored data, without a model.
const STARTERS = [
  "What should I remove first?",
  "Explain my highest-risk finding in simple words.",
  "Should I use Vanish Erase or Full Erase?",
  "How do I factory reset an Android phone?",
];

// Local answers can take minutes on a small PC, so the wait is shown, not just a spinner.
function Waiting({ cloud }) {
  const [secs, setSecs] = useState(0);
  useEffect(() => {
    const t0 = Date.now();
    const t = setInterval(() => setSecs(Math.round((Date.now() - t0) / 1000)), 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="msg assistant muted" role="status">
      <span className="dots" aria-hidden="true" />
      {cloud ? "Waiting for the cloud model" : "Working on this computer"} · {secs} s
      {!cloud && secs >= 20 && (
        <div className="small">
          The first answer is the slowest, because the model has to load. You can use other pages
          while you wait; the answer will be here when you come back.
        </div>
      )}
    </div>
  );
}

export default function Assistant({ setTab, setNotice, question }) {
  const [status, setStatus] = useState(null);
  const [style, setStyle] = useState("simple");
  const [useCloud, setUseCloud] = useState(false);
  const [showNotice, setShowNotice] = useState(false);
  const [understood, setUnderstood] = useState(false);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const box = useRef(null);
  const field = useRef(null);

  useEffect(() => {
    api.assistantStatus().then(setStatus).catch((e) => setNotice({ kind: "error", text: e.message }));
  }, [setNotice]);
  // A question picked on another page is filled in, never sent by itself.
  useEffect(() => {
    if (question) {
      setInput(question.text);
      field.current?.focus();
    }
  }, [question, status]);
  useEffect(() => {
    if (box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [messages, busy]);

  const send = async (text, askModel = false) => {
    const q = text.trim();
    if (!q || busy) return;
    const history = messages.map((m) => ({ role: m.role, content: m.content }));
    setMessages((m) => [...m, { role: "user", content: q }]);
    setInput("");
    setBusy(true);
    const t0 = Date.now();
    try {
      const r = await api.assistantChat(q, history, style, useCloud, askModel);
      setMessages((m) => [
        ...m,
        { role: "assistant", content: r.reply, guard: r.guard_note, proposals: r.proposals, tools: r.tools_used, refused: r.refused, cloud: r.cloud, instant: r.instant, question: q, secs: Math.round((Date.now() - t0) / 1000) },
      ]);
    } catch (e) {
      setMessages((m) => [...m, { role: "assistant", content: e.message, error: true }]);
    } finally {
      setBusy(false);
    }
  };

  if (!status) return <p className="muted">Checking the model on this computer…</p>;
  const canChat = status.available || (useCloud && status.cloud?.enabled);
  return (
    <div className="chat-layout">
      <section className="panel chat-panel">
      <div className="chat" ref={box} aria-live="polite">
        {messages.length === 0 && (
          <div className="chat-empty">
            <h2>What would you like to know?</h2>
            <p className="muted">
              Answers come from your stored findings. Common questions, like these, are answered at
              once; others go to the model. The assistant cannot erase or send anything.
            </p>
            <div className="starters">
              {STARTERS.map((s) => (
                <button key={s} className="secondary" disabled={busy} onClick={() => send(s)}>
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={`msg ${m.role}${m.error ? " error" : ""}`}>
            {/* Model output is never rendered as HTML or links. */}
            {m.cloud && <span className="tag pending">answered by the cloud model (redacted)</span>}
            {m.role === "assistant" ? <RichText text={m.content} /> : <div className="text">{m.content}</div>}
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
            {m.instant && (
              <div className="muted small">
                Instant answer from your stored data, no AI used.{" "}
                {canChat && (
                  <button className="link" disabled={busy} onClick={() => send(m.question, true)}>
                    Ask the model instead
                  </button>
                )}
              </div>
            )}
            {m.tools?.length > 0 && (
              <div className="muted small">
                Looked at: {[...new Set(m.tools.filter((t) => t.ok).map((t) => TOOL_LABELS[t.tool] || t.tool))].join(", ") || "nothing"}
                {m.secs !== undefined && ` · ${m.secs} s`}
              </div>
            )}
          </div>
        ))}
        {busy && <Waiting cloud={useCloud} />}
      </div>

      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault();
          send(input);
        }}
      >
        <input
          ref={field}
          aria-label="Your question"
          placeholder={canChat ? "Ask about your findings, scores or how to remove something" : "Common questions work now; start Ollama for the rest"}
          value={input}
          maxLength={4000}
          disabled={busy}
          onChange={(e) => setInput(e.target.value)}
        />
        <button disabled={busy || !input.trim()}>Send</button>
      </form>
      </section>

      <aside className="chat-side">
        <section className="panel">
          <h2>Model</h2>
          {status.available ? (
            <p>
              <span className="tag active">on this computer</span> {status.model}
            </p>
          ) : (
            <>
              <span className="tag pending">not available</span>
              <p className="notice warn small">{status.error}</p>
            </>
          )}
          <p className="muted small">
            Runs through Ollama. Your findings do not leave this PC unless you switch on the cloud
            model below. It can be wrong, so check what it says.
          </p>
          <strong className="small">Answer style</strong>
          <label className="inline">
            <input type="radio" name="style" checked={style === "simple"} onChange={() => setStyle("simple")} />
            Simple language
          </label>
          <label className="inline">
            <input type="radio" name="style" checked={style === "technical"} onChange={() => setStyle("technical")} />
            Technical
          </label>
          {messages.length > 0 && (
            <button className="secondary" disabled={busy} onClick={() => setMessages([])}>
              Clear chat
            </button>
          )}
        </section>
        <section className="panel">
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
        </section>
      </aside>
    </div>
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

