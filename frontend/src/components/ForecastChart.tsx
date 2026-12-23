import { useState } from "react";
import { dayKey, dayLabel, formatTime, pct, verdictLimits } from "../format";
import type { HourlyPoint, TimeChoice, Window } from "../types";
import { ChartFrame } from "./ChartFrame";
import { CategoryBadge } from "./Badges";

const MAX = 500;
const Y_TICKS = [0, 100, 200, 300, 400, 500];

function inWindow(p: HourlyPoint, w: Window | TimeChoice | null): boolean {
  if (!w) return false;
  const t = Date.parse(p.time);
  return t >= Date.parse(w.start) && t < Date.parse(w.end);
}

/**
 * Emphasis column chart: modelled AQI for each practice hour; the best window's hours
 * in the accent, every other hour grey. Dashed reference lines mark where the
 * "Recommended" and "Caution" verdicts end.
 */
export function ForecastChart({ hourly, best, timeZone, standard, nowMs, calibration, groundName }: {
  hourly: HourlyPoint[]; best: Window | TimeChoice | null; timeZone: string; standard: "naqi" | "us_epa";
  nowMs: number; calibration: number; groundName: string;
}) {
  const [active, setActive] = useState<number | null>(null);
  const points = hourly.filter((p) => p.in_practice_hours);
  const limits = verdictLimits(standard);

  const days: { key: string; label: string; items: { p: HourlyPoint; i: number }[] }[] = [];
  points.forEach((p, i) => {
    const key = dayKey(p.time, timeZone);
    let d = days.find((x) => x.key === key);
    if (!d) days.push((d = { key, label: dayLabel(p.time, nowMs, timeZone), items: [] }));
    d.items.push({ p, i });
  });
  const bestLabelIndex = points.findIndex((p) => inWindow(p, best) && p.aqi === best?.aqi);

  const table = (
    <table className="data-table">
      <thead><tr><th scope="col">Hour</th><th scope="col">Forecast AQI</th><th scope="col">Category</th><th scope="col">PM2.5 µg/m³</th><th scope="col">Best window</th></tr></thead>
      <tbody>
        {points.map((p) => (
          <tr key={p.time}>
            <th scope="row">{dayLabel(p.time, nowMs, timeZone)} {formatTime(p.time, timeZone)}</th>
            <td className="num">{p.aqi ?? "–"}</td>
            <td>{p.category ?? "Unknown"}</td>
            <td className="num">{p.pm25 ?? "–"}</td>
            <td>{inWindow(p, best) ? "yes" : ""}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );

  if (points.length === 0) {
    return <p className="muted">No forecast hours inside practice time.</p>;
  }

  return (
    <ChartFrame
      title={`Forecast by hour at ${groundName}`}
      caption={<>Modelled forecast (not a measurement){calibration !== 1
        ? `, scaled ×${calibration.toFixed(2)} to match the measured air at this ground`
        : ", not adjusted: no trustworthy station measurement to anchor it"}. Highlighted: the best window. Each column is the
        hour's AQI; a window is judged by its worst hour.</>}
      table={table}
    >
      <div className="cols">
        <div className="cols__plot">
          <div className="cols__y" aria-hidden="true">
            {Y_TICKS.map((t) => <span key={t} style={{ bottom: `${pct(t, MAX)}%` }}>{t}</span>)}
          </div>
          <div className="cols__area">
            {Y_TICKS.map((t) => <span key={t} className="hgrid" style={{ bottom: `${pct(t, MAX)}%` }} aria-hidden="true" />)}
            {[["Recommended", limits.recommended], ["Caution", limits.caution]].map(([name, v]) => (
              <span key={name} className="refline" style={{ bottom: `${pct(v as number, MAX)}%` }} aria-hidden="true">
                <span className="refline__label">{name} ≤{v}</span>
              </span>
            ))}
            <div className="cols__days">
              {days.map((d) => (
                <div key={d.key} className="cols__day" style={{ flex: d.items.length }}>
                  <div className="cols__bars">
                    {d.items.map(({ p, i }) => {
                      const hit = inWindow(p, best);
                      const h = p.aqi === null ? 0 : pct(p.aqi, MAX);
                      return (
                        <div
                          key={p.time}
                          className={`col${hit ? " col--best" : ""}${active === i ? " is-active" : ""}`}
                          role="button"
                          tabIndex={0}
                          aria-label={`${d.label} ${formatTime(p.time, timeZone)}: AQI ${p.aqi ?? "unknown"}${hit ? ", in the best window" : ""}`}
                          onPointerEnter={() => setActive(i)}
                          onPointerLeave={() => setActive((v) => (v === i ? null : v))}
                          onFocus={() => setActive(i)}
                          onBlur={() => setActive((v) => (v === i ? null : v))}
                          onKeyDown={(e) => {
                            // A button: Enter and Space show or hide this hour's readout.
                            if (e.key !== "Enter" && e.key !== " ") return;
                            e.preventDefault();
                            setActive((v) => (v === i ? null : i));
                          }}
                        >
                          <span className="col__bar" style={{ height: `${h}%` }} />
                          {i === bestLabelIndex && <span className="col__label" style={{ bottom: `${h}%` }}>{p.aqi}</span>}
                          {active === i && (
                            <div className="tooltip tooltip--col" role="status" style={{ bottom: `calc(${h}% + 8px)` }}>
                              <strong className="tooltip__value">AQI {p.aqi ?? "–"}</strong>
                              <span className="tooltip__row">{d.label} {formatTime(p.time, timeZone)}</span>
                              <CategoryBadge category={p.category} standard={standard} size="sm" />
                              <span className="tooltip__row tooltip__muted">PM2.5 {p.pm25 ?? "–"} µg/m³</span>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
        <div className="cols__x" aria-hidden="true">
          <span className="cols__y-spacer" />
          <div className="cols__days">
            {days.map((d) => (
              <div key={d.key} className="cols__day" style={{ flex: d.items.length }}>
                <div className="cols__ticks">
                  {d.items.map(({ p }, k) => <span key={p.time}>{k % 2 === 0 ? formatTime(p.time, timeZone).slice(0, 2) : ""}</span>)}
                </div>
                <div className="cols__daylabel">{d.label}</div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </ChartFrame>
  );
}
