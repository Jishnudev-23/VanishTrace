import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";

const fmt = (iso) => (iso ? new Date(iso).toLocaleString() : "—");

function lastText(s) {
  if (!s.last_run_at) return "not run yet";
  const r = s.last_result || {};
  if (r.status === "started") return `${fmt(s.last_run_at)} (scan #${s.last_scan_id}, running)`;
  return (
    `${fmt(s.last_run_at)} (scan #${s.last_scan_id}): ${r.verified_erased ?? 0} verified erased, ` +
    `${r.still_found ?? 0} still found, ${r.returned ?? 0} returned, ${r.new ?? 0} new`
  );
}

// Scheduled re-scan for one original scan. Each run goes through the same consent check as
// the "Re-scan and check" button, so a target's schedule stops when their consent ends.
export default function ScheduleBox({ scan, setNotice }) {
  const rootId = scan.rescan_of || scan.id;
  const [data, setData] = useState(null);
  const [interval, setIntervalDays] = useState(30);
  const load = useCallback(
    () => api.schedules().then(setData).catch((e) => setNotice({ kind: "error", text: e.message })),
    [setNotice],
  );
  useEffect(() => {
    load();
  }, [load]);
  if (!data) return null;
  const s = data.schedules.find((x) => x.scan_id === rootId);
  const act = async (fn) => {
    try {
      await fn();
      load();
    } catch (e) {
      setNotice({ kind: "error", text: e.message });
    }
  };

  return (
    <div className="schedule small">
      <strong>Scheduled re-scan</strong>{" "}
      {s ? (
        <>
          every {s.interval_days} days ·{" "}
          {s.paused ? (
            <span className="tag failed">paused</span>
          ) : (
            <>next {fmt(s.next_run_at)}</>
          )}{" "}
          · last {lastText(s)}
          {s.paused && s.pause_reason && <div className="muted">{s.pause_reason}</div>}
          <div>
            <button className="secondary" onClick={() => act(() => api.pauseSchedule(s.id, !s.paused))}>
              {s.paused ? "Resume" : "Pause"}
            </button>{" "}
            <button className="secondary" onClick={() => act(() => api.deleteSchedule(s.id))}>
              Remove schedule
            </button>
          </div>
        </>
      ) : (
        <>
          <span className="muted">off. Re-run this scan's exact scope every</span>{" "}
          <select
            aria-label="Re-scan interval"
            value={interval}
            onChange={(e) => setIntervalDays(Number(e.target.value))}
          >
            {data.intervals.map((d) => (
              <option key={d} value={d}>
                {d} days
              </option>
            ))}
          </select>{" "}
          <button className="secondary" onClick={() => act(() => api.setSchedule(rootId, interval))}>
            Turn on
          </button>
          <div className="muted">
            Runs while VanishTrace is open or in the tray (see Settings); a run missed while it was closed happens once at the
            next start. A target's scan needs their consent to still be valid.
          </div>
        </>
      )}
    </div>
  );
}
