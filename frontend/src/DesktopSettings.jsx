import { useEffect, useState } from "react";
import { api } from "./api.js";

export default function DesktopSettings() {
  return (
    <>
      <Background />
      <Updates />
    </>
  );
}

function Updates() {
  const [state, setState] = useState({});
  const check = async () => {
    setState({ busy: true });
    try {
      setState({ result: await api.checkUpdates() });
    } catch (e) {
      setState({ error: e.message });
    }
  };
  const r = state.result;
  return (
    <section className="panel narrow">
      <h2>Updates</h2>
      <p className="muted small">
        Asks GitHub for the newest version, only when you press the button. Nothing is downloaded or
        installed by itself.
      </p>
      <button className="secondary" disabled={state.busy} onClick={check}>
        {state.busy ? "Checking…" : "Check for updates"}
      </button>
      {state.error && <div className="notice error">{state.error}</div>}
      {r && (
        <div className={`notice ${r.newer ? "warn" : "ok"}`}>
          {r.newer ? (
            <>
              Version {r.latest} is available (you have {r.current}).{" "}
              <a href={r.url} target="_blank" rel="noreferrer">
                Open the release page
              </a>
            </>
          ) : r.latest ? (
            `You have the newest version (${r.current}).`
          ) : (
            `You have version ${r.current}. No release has been published yet.`
          )}
        </div>
      )}
    </section>
  );
}

// Tray and notification switches. Shown only inside the desktop app.
function Background() {
  const [view, setView] = useState(null);
  const [notice, setNotice] = useState(null);
  const fail = (e) => setNotice({ kind: "error", text: e.message });
  useEffect(() => {
    api.desktop().then(setView).catch(fail);
  }, []);

  if (!view?.available) return notice && <div className={`notice ${notice.kind}`}>{notice.text}</div>;
  const save = async (change) => {
    setNotice(null);
    const next = { ...view, ...change };
    try {
      setView(await api.saveDesktop(next.background, next.notify, change.startup));
    } catch (e) {
      fail(e);
    }
  };

  return (
    <section className="panel narrow">
      <h2>Background and notifications</h2>
      {!view.tray && (
        <p className="notice warn">
          The icon near the clock could not be shown, so closing the window always quits VanishTrace.
        </p>
      )}
      <label className="inline">
        <input
          type="checkbox"
          checked={view.background}
          onChange={(e) => save({ background: e.target.checked })}
        />
        Keep running when I close the window
      </label>
      <p className="muted small">
        Scheduled re-scans keep running. Open or quit VanishTrace from its icon near the clock.
      </p>
      {view.startup.available && (
        <>
          <label className="inline">
            <input
              type="checkbox"
              checked={view.startup.enabled}
              onChange={(e) => save({ startup: e.target.checked })}
            />
            Start with Windows
          </label>
          <p className="muted small">Starts hidden, as the icon near the clock.</p>
          {view.startup.blocked && (
            <p className="notice warn">
              Windows has this switched off. Turn VanishTrace on under Task Manager, Startup apps.
            </p>
          )}
        </>
      )}
      <label className="inline">
        <input type="checkbox" checked={view.notify} onChange={(e) => save({ notify: e.target.checked })} />
        Notify me about scheduled re-scans
      </label>
      <p className="muted small">
        When one finishes, is paused or fails. Notifications show counts only, never an email address
        or a finding.
      </p>
      <button
        className="secondary"
        disabled={!view.tray}
        onClick={async () => {
          try {
            await api.testNotification();
            setNotice({
              kind: "ok",
              text: "Test sent. If nothing appeared, check Windows notification settings and Do not disturb.",
            });
          } catch (e) {
            fail(e);
          }
        }}
      >
        Send a test notification
      </button>
      {notice && <div className={`notice ${notice.kind}`}>{notice.text}</div>}
    </section>
  );
}
