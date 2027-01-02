import { useEffect, useState } from "react";
import { api } from "./api.js";

// Tray and notification switches. Shown only inside the desktop app.
export default function DesktopSettings() {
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
      setView(await api.saveDesktop(next.background, next.notify));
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
        Scheduled re-scans keep running. Open or quit VanishTrace from its icon near the clock. It does
        not start with Windows.
      </p>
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
