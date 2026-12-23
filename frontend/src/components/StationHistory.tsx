import { useEffect, useState, type KeyboardEvent, type PointerEvent } from "react";
import { ApiError, HISTORY_RANGES, fetchHistory } from "../api";
import { dayLabel, formatAgo, formatTime, niceScale, pct, timeTicks } from "../format";
import type { HistoryGap, HistoryReading, StationHistory as History } from "../types";
import { ChartFrame } from "./ChartFrame";

type Pollutant = "pm25" | "pm10";
const POLLUTANTS: { key: Pollutant; label: string }[] = [
  { key: "pm25", label: "PM2.5" },
  { key: "pm10", label: "PM10" },
];
/** Up to this many reports every one gets a marker; beyond it only isolated reports do. */
const ALL_MARKERS_UP_TO = 48;

interface Point { ms: number; iso: string; value: number; pm25: number | null; pm10: number | null }

/**
 * One station's stored reports over a recent window (GET /history), with its reporting gaps.
 * Measured values only: nothing is interpolated, and the line is never drawn across a gap.
 */
export function StationHistory({ stationId, stationName, timeZone, nowMs }: {
  stationId: string; stationName: string; timeZone: string; nowMs: number;
}) {
  const [hours, setHours] = useState<number>(HISTORY_RANGES[0].hours);
  const [pollutant, setPollutant] = useState<Pollutant>("pm25");
  const [data, setData] = useState<History | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const ctl = new AbortController();
    setLoading(true);
    setError(null);
    fetchHistory(stationId, hours, ctl.signal).then(
      (h) => {
        if (ctl.signal.aborted) return;
        setData(h);
        setLoading(false);
      },
      (e: unknown) => {
        if (ctl.signal.aborted || (e as Error).name === "AbortError") return;
        setData(null);
        setError(e instanceof ApiError ? e.message : "Something went wrong while loading the history.");
        setLoading(false);
      },
    );
    return () => ctl.abort();
  }, [stationId, hours, attempt]);

  return (
    <div className="history" aria-busy={loading}>
      <div className="history__controls">
        <label className="history__range">
          Range{" "}
          <select value={hours} onChange={(e) => setHours(Number(e.target.value))}>
            {HISTORY_RANGES.map((r) => <option key={r.hours} value={r.hours}>{r.label}</option>)}
          </select>
        </label>
        <div className="seg" role="group" aria-label="Pollutant">
          {POLLUTANTS.map((p) => (
            <button key={p.key} type="button" aria-pressed={pollutant === p.key} onClick={() => setPollutant(p.key)}>
              {p.label}
            </button>
          ))}
        </div>
        {/* Switching range keeps the previous data on screen until the new range arrives. */}
        {loading && data && <span className="muted small" role="status">Updating…</span>}
      </div>

      {loading && !data && !error && <p className="muted small" role="status">Loading history…</p>}
      {error && (
        <p className="history__error" role="alert">
          Couldn't load the history: {error}{" "}
          <button type="button" className="link-button" onClick={() => setAttempt((a) => a + 1)}>Try again</button>
        </p>
      )}
      {data && !error && (
        <HistoryBody data={data} pollutant={pollutant} stationName={stationName} timeZone={timeZone} nowMs={nowMs} />
      )}
    </div>
  );
}

function spanLabel(sinceMs: number, untilMs: number): string {
  const h = Math.round((untilMs - sinceMs) / 3_600_000);
  return HISTORY_RANGES.find((r) => r.hours === h)?.label ?? `${h} h`;
}

function fmt(v: number | null): string {
  if (v === null) return "–";
  return Number.isInteger(v) ? String(v) : v.toFixed(1);
}

/** Runs of consecutive reports with a value; a run ends at a reporting gap or a report without this pollutant. */
function segmentsOf(readings: HistoryReading[], gaps: HistoryGap[], pollutant: Pollutant): Point[][] {
  const gapStarts = new Set(gaps.map((g) => Date.parse(g.from)));
  const out: Point[][] = [];
  let run: Point[] = [];
  for (const r of readings) {
    const value = r[pollutant];
    const ms = Date.parse(r.reported_at);
    if (value === null) {
      if (run.length) out.push(run);
      run = [];
      continue;
    }
    run.push({ ms, iso: r.reported_at, value, pm25: r.pm25, pm10: r.pm10 });
    if (gapStarts.has(ms)) {
      out.push(run);
      run = [];
    }
  }
  if (run.length) out.push(run);
  return out;
}

function HistoryBody({ data, pollutant, stationName, timeZone, nowMs }: {
  data: History; pollutant: Pollutant; stationName: string; timeZone: string; nowMs: number;
}) {
  const [activeRaw, setActive] = useState<number | null>(null);

  const sinceMs = Date.parse(data.since);
  const untilMs = Date.parse(data.until);
  const spanMs = Math.max(1, untilMs - sinceMs);
  const range = spanLabel(sinceMs, untilMs);
  const when = (iso: string) => `${dayLabel(iso, nowMs, timeZone)} ${formatTime(iso, timeZone)}`;
  const pLabel = POLLUTANTS.find((p) => p.key === pollutant)!.label;
  const n = data.readings.length;

  // Empty: nothing stored. Same answer for "never collected", an unknown id, or a quiet station.
  if (n === 0) {
    return (
      <p className="muted small">
        No reports from this station were stored in the last {range}. Either it hasn't reported, or data
        collection wasn't running or couldn't reach the data provider in that time.
      </p>
    );
  }

  const silent = data.gaps.find((g) => g.to === null);
  const leading = data.gaps.find((g) => g.from === data.since && g.to !== null);
  const segments = segmentsOf(data.readings, data.gaps, pollutant);
  const points = segments.flat();
  const active = activeRaw !== null && activeRaw < points.length ? activeRaw : null;
  const { max, step } = niceScale(Math.max(0, ...points.map((p) => p.value)));
  const x = (ms: number) => pct(ms - sinceMs, spanMs);
  const y = (v: number) => pct(v, max);
  const yTicks = Array.from({ length: Math.round(max / step) + 1 }, (_, i) => i * step);
  const isolated = new Set(segments.filter((s) => s.length === 1).map((s) => s[0].ms));
  const markers = points.length <= ALL_MARKERS_UP_TO ? points : points.filter((p) => isolated.has(p.ms));

  const nearest = (t: number) => {
    let best = 0;
    for (let i = 1; i < points.length; i++) if (Math.abs(points[i].ms - t) < Math.abs(points[best].ms - t)) best = i;
    return best;
  };
  const onMove = (e: PointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    if (r.width <= 0 || points.length === 0) return;
    setActive(nearest(sinceMs + ((e.clientX - r.left) / r.width) * spanMs));
  };
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (points.length === 0) return;
    const last = points.length - 1;
    const next = e.key === "ArrowRight" ? Math.min(last, (active ?? -1) + 1)
      : e.key === "ArrowLeft" ? Math.max(0, (active ?? points.length) - 1)
      : e.key === "Home" ? 0 : e.key === "End" ? last
      // Enter/Space reveal a report like hovering does: keep the current one, or show the first.
      : e.key === "Enter" || e.key === " " ? (active ?? 0) : null;
    if (next === null) return;
    e.preventDefault();
    setActive(next);
  };

  // Table: reports and gaps in time order (a gap sorts just after the report it follows).
  const rows = [
    ...data.readings.map((r) => ({ key: Date.parse(r.reported_at), reading: r, gap: null })),
    ...data.gaps.map((g) => ({ key: Date.parse(g.from) + 0.5, reading: null, gap: g })),
  ].sort((a, b) => a.key - b.key);
  const table = (
    <table className="data-table">
      <thead><tr><th scope="col">Time</th><th scope="col">PM2.5 µg/m³</th><th scope="col">PM10 µg/m³</th></tr></thead>
      <tbody>
        {rows.map((row) => row.reading ? (
          <tr key={`r-${row.reading.reported_at}`}>
            <th scope="row">{when(row.reading.reported_at)}</th>
            <td className="num">{fmt(row.reading.pm25)}</td>
            <td className="num">{fmt(row.reading.pm10)}</td>
          </tr>
        ) : (
          <tr key={`g-${row.gap!.from}`} className="data-table__gap">
            <th scope="row">{when(row.gap!.from)} – {row.gap!.to ? when(row.gap!.to) : "now"}</th>
            <td colSpan={2}>No report for {row.gap!.hours.toFixed(1)} h</td>
          </tr>
        ))}
      </tbody>
    </table>
  );

  const a = active !== null ? points[active] : null;
  return (
    <>
      <p className="history__summary">
        {n} report{n === 1 ? "" : "s"} stored in the last {range}
        {data.last_reported_at && <> · last reported {formatAgo(data.last_reported_at, nowMs)}</>}
      </p>
      {silent && (
        <p className="history__warn">No report since {when(silent.from)} ({formatAgo(silent.from, nowMs)}).</p>
      )}
      {leading && (
        <p className="muted small">
          Nothing stored before {when(leading.to!)}: the station may not have reported, or collection may not have been
          running yet.
        </p>
      )}

      <ChartFrame
        title={`${pLabel} reports from ${stationName}`}
        caption={<>Measured by the station (not a forecast), in µg/m³. Shaded: no stored report for more than 2 h, which
          means the station didn't report or data collection failed; the line is never drawn across a gap. {data.note}</>}
        table={table}
      >
        {points.length === 0 ? (
          <p className="muted small">This station reported no {pLabel} in this range. Use “Show as table” for its other values.</p>
        ) : (
          <div className="hist">
            <div className="hist__plot">
              <div className="hist__y" aria-hidden="true">
                {yTicks.map((t) => <span key={t} style={{ bottom: `${pct(t, max)}%` }}>{t}</span>)}
              </div>
              <div
                className="hist__area"
                role="slider"
                tabIndex={0}
                aria-valuemin={0}
                aria-valuemax={points.length - 1}
                aria-valuenow={active ?? 0}
                aria-valuetext={a ? `${pLabel} ${fmt(a.value)} µg/m³, ${when(a.iso)}` : "No report selected"}
                aria-label={`${pLabel} at ${stationName}, last ${range}: ${points.length} report${points.length === 1 ? "" : "s"}, `
                  + `highest ${fmt(Math.max(...points.map((p) => p.value)))} µg/m³. Arrow keys step through the reports.`}
                onPointerMove={onMove}
                onPointerLeave={() => setActive(null)}
                onKeyDown={onKey}
                onBlur={() => setActive(null)}
              >
                {yTicks.map((t) => <span key={t} className="hgrid" style={{ bottom: `${pct(t, max)}%` }} aria-hidden="true" />)}
                {data.gaps.map((g) => {
                  const left = x(Date.parse(g.from));
                  const right = x(g.to ? Date.parse(g.to) : untilMs);
                  return <span key={g.from} className="hist__gap" style={{ left: `${left}%`, width: `${Math.max(0, right - left)}%` }} aria-hidden="true" />;
                })}
                <svg className="hist__svg" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
                  {segments.filter((s) => s.length > 1).map((s) => (
                    <polyline key={s[0].iso} className="hist__line" points={s.map((p) => `${x(p.ms)},${100 - y(p.value)}`).join(" ")} />
                  ))}
                </svg>
                {markers.map((p) => (
                  <span key={p.iso} className="hist__dot" style={{ left: `${x(p.ms)}%`, bottom: `${y(p.value)}%` }} aria-hidden="true" />
                ))}
                {a && (
                  <>
                    <span className="hist__cross" style={{ left: `${x(a.ms)}%` }} aria-hidden="true" />
                    <span className="hist__dot hist__dot--active" style={{ left: `${x(a.ms)}%`, bottom: `${y(a.value)}%` }} aria-hidden="true" />
                    <div className="tooltip tooltip--hist" role="status"
                         style={{ left: `${Math.min(85, Math.max(15, x(a.ms)))}%`, bottom: `calc(${y(a.value)}% + 12px)` }}>
                      <strong className="tooltip__value">{pLabel} {fmt(a.value)} µg/m³</strong>
                      <span className="tooltip__row">{when(a.iso)}</span>
                      <span className="tooltip__row tooltip__muted">
                        {pollutant === "pm25" ? `PM10 ${fmt(a.pm10)}` : `PM2.5 ${fmt(a.pm25)}`} µg/m³
                      </span>
                    </div>
                  </>
                )}
              </div>
            </div>
            <div className="hist__x" aria-hidden="true">
              {timeTicks(sinceMs, untilMs, timeZone).map((t) => <span key={t.ms} style={{ left: `${x(t.ms)}%` }}>{t.label}</span>)}
            </div>
          </div>
        )}
      </ChartFrame>
    </>
  );
}
