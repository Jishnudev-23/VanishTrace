import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";

export default function Devices({ setNotice }) {
  const [data, setData] = useState(null);
  const load = useCallback(
    () => api.devicesGuide().then(setData).catch((e) => setNotice({ kind: "error", text: e.message })),
    [setNotice],
  );
  useEffect(() => {
    load();
  }, [load]);
  if (!data) return null;

  const tick = async (step, done) => {
    try {
      await api.deviceStep(step, done);
      load();
    } catch (e) {
      setNotice({ kind: "error", text: e.message });
    }
  };

  return (
    <>
      <section className="panel">
        <h2>Secure your devices</h2>
        <p className="muted">
          For your own phones, tablets and computers. If a device is lost, stolen, sold or no longer
          used, remove it from your accounts and sign it out. Each link opens the platform's own page,
          where you sign in yourself. VanishTrace never locates devices and does not see or store
          device names, locations or account details; it only remembers which steps you ticked.
        </p>
      </section>
      {data.platforms.map((p) => (
        <section className="panel" key={p.id}>
          <h2>{p.name}</h2>
          <p className="small">
            {p.links.map((l) => (
              <a key={l.url} className="linkbtn" href={l.url} target="_blank" rel="noopener noreferrer">
                {l.label}
              </a>
            ))}
          </p>
          <table className="steps">
            <tbody>
              {p.steps.map((s) => (
                <tr key={s.id}>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={s.title}
                      checked={Boolean(s.done_at)}
                      onChange={(e) => tick(s.id, e.target.checked)}
                    />
                  </td>
                  <td>
                    <strong>{s.title}</strong>
                    <div className="muted small">{s.help}</div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}
    </>
  );
}
