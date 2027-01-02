import { useEffect, useState } from "react";
import { api } from "./api.js";

// Email (SMTP) setup, so sign-in and consent codes can be sent. The password is stored in the
// Windows keyring, never in VanishTrace's data folder.
export default function EmailSetup({ onSaved, firstRun }) {
  const [view, setView] = useState(null);
  const [form, setForm] = useState({ host: "", port: 587, user: "", sender: "", password: "" });
  const [notice, setNotice] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .emailSetup()
      .then((v) => {
        setView(v);
        setForm((f) => ({
          ...f,
          host: v.host || "",
          port: v.port || 587,
          user: v.user || "",
          sender: v.from || "",
        }));
      })
      .catch((e) => setNotice({ kind: "error", text: e.message }));
  }, []);

  const set = (k) => (e) => setForm({ ...form, [k]: k === "port" ? Number(e.target.value) : e.target.value });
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

  if (view?.from_env) {
    return (
      <section className="panel narrow">
        <h2>Email</h2>
        <p className="muted">
          Email is set by environment variables (VT_SMTP_HOST = {view.host}). Change it there.
        </p>
      </section>
    );
  }

  return (
    <section className="panel narrow">
      <h2>{firstRun ? "Set up email first" : "Email settings"}</h2>
      <p className="muted">
        VanishTrace sends a 6-digit code to prove you own an email address, and consent requests
        to targets. Enter your mail provider's SMTP settings. For Gmail or Outlook, use an app
        password (made in your account's security settings), not your normal password. The password
        is stored in the Windows keyring, not in VanishTrace's data folder.
      </p>
      {notice && <div className={`notice ${notice.kind}`}>{notice.text}</div>}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          run(async () => {
            const v = await api.saveEmailSetup(form);
            setView(v);
            setForm({ ...form, password: "" });
            setNotice({ kind: "ok", text: "Saved." });
            onSaved?.(v);
          });
        }}
      >
        <label>
          SMTP server
          <input required placeholder="smtp.gmail.com" value={form.host} onChange={set("host")} />
        </label>
        <label>
          Port
          <input type="number" min="1" max="65535" value={form.port} onChange={set("port")} />
        </label>
        <label>
          User name
          <input placeholder="you@gmail.com" value={form.user} onChange={set("user")} />
        </label>
        <label>
          From address
          <input type="email" placeholder="you@gmail.com" value={form.sender} onChange={set("sender")} />
        </label>
        <label>
          Password {view?.has_password && <span className="muted small">(stored; leave empty to keep it)</span>}
          <input type="password" autoComplete="new-password" value={form.password} onChange={set("password")} />
        </label>
        <button disabled={busy}>Save</button>{" "}
        {view?.configured && (
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() =>
              run(async () => {
                const r = await api.testEmail();
                setNotice({ kind: "ok", text: `Test email sent to ${r.to}. Check that inbox.` });
              })
            }
          >
            Send test email
          </button>
        )}
      </form>
    </section>
  );
}
