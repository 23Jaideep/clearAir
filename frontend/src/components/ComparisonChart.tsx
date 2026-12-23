import { useState } from "react";
import { pct } from "../format";
import type { Assessment } from "../types";
import { ChartFrame } from "./ChartFrame";
import { CategoryBadge, ConfidenceBadge } from "./Badges";

const MAX = 500;
const TICKS = [0, 100, 200, 300, 400, 500];

/**
 * Range plot on one shared AQI axis: the band is each ground's plausible range,
 * the dot its best estimate. A wide band means weak evidence. The chosen ground is
 * the emphasised series (accent); the others are context (grey).
 */
export function ComparisonChart({ assessments, ranking, chosenId, standard }: {
  assessments: Assessment[]; ranking: string[]; chosenId: string | null; standard: "naqi" | "us_epa";
}) {
  const [active, setActive] = useState<string | null>(null);
  const rows = [...assessments].sort((a, b) => ranking.indexOf(a.ground_id) - ranking.indexOf(b.ground_id));

  const table = (
    <table className="data-table">
      <thead>
        <tr><th scope="col">Ground</th><th scope="col">Best estimate</th><th scope="col">Plausible range</th><th scope="col">Confidence</th><th scope="col">Evidence</th></tr>
      </thead>
      <tbody>
        {rows.map((a) => (
          <tr key={a.ground_id}>
            <th scope="row">{a.ground_name}{a.ground_id === chosenId ? " (chosen)" : ""}</th>
            <td className="num">{a.has_data ? `${a.aqi} · ${a.category}` : "No estimate"}</td>
            <td className="num">{a.has_data ? `${a.aqi_low}–${a.aqi_high}` : "–"}</td>
            <td>{a.confidence_label} ({a.confidence.toFixed(2)})</td>
            <td>{a.evidence}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );

  return (
    <ChartFrame
      title="How sure are we about each ground?"
      caption={<>Dot: best estimate of the AQI now. Band: the range it could plausibly be in. The band widens as the evidence gets
        older or farther away, so a narrow band beats a wide one that merely starts lower.</>}
      table={table}
    >
      <div className="range-plot" role="group" aria-label="Plausible AQI range per ground">
        {rows.map((a) => {
          const chosen = a.ground_id === chosenId;
          const isActive = active === a.ground_id;
          return (
            <div
              key={a.ground_id}
              role="button"
              tabIndex={0}
              className={`range-row${chosen ? " range-row--chosen" : ""}${isActive ? " is-active" : ""}`}
              onPointerEnter={() => setActive(a.ground_id)}
              onPointerLeave={() => setActive((v) => (v === a.ground_id ? null : v))}
              onFocus={() => setActive(a.ground_id)}
              onBlur={() => setActive((v) => (v === a.ground_id ? null : v))}
              onKeyDown={(e) => {
                // A button: Enter and Space show or hide this ground's readout.
                if (e.key !== "Enter" && e.key !== " ") return;
                e.preventDefault();
                setActive((v) => (v === a.ground_id ? null : a.ground_id));
              }}
              aria-label={a.has_data
                ? `${a.ground_name}: AQI about ${a.aqi}, plausibly ${a.aqi_low} to ${a.aqi_high}, ${a.confidence_label} confidence`
                : `${a.ground_name}: no estimate`}
            >
              <div className="range-row__name">
                <span className="range-row__label">{a.ground_name}</span>
                <ConfidenceBadge label={a.confidence_label} value={a.confidence} />
              </div>
              <div className="range-row__track">
                {TICKS.map((t) => <span key={t} className="gridline" style={{ left: `${pct(t, MAX)}%` }} aria-hidden="true" />)}
                {a.has_data && a.aqi !== null && a.aqi_low !== null && a.aqi_high !== null ? (
                  <>
                    <span className="range-band" style={{ left: `${pct(a.aqi_low, MAX)}%`, width: `${pct(a.aqi_high, MAX) - pct(a.aqi_low, MAX)}%` }} aria-hidden="true" />
                    <span className="range-dot" style={{ left: `${pct(a.aqi, MAX)}%` }} aria-hidden="true" />
                    <span className="range-value" style={{ left: `${pct(a.aqi, MAX)}%` }} aria-hidden="true">{a.aqi}</span>
                    {isActive && (
                      <div className="tooltip" role="status" style={{ left: `${pct(a.aqi, MAX)}%` }}>
                        <strong className="tooltip__value">AQI ~{a.aqi}</strong>
                        <span className="tooltip__row">range {a.aqi_low}–{a.aqi_high}</span>
                        <CategoryBadge category={a.category} standard={standard} size="sm" />
                        <span className="tooltip__row tooltip__muted">{a.evidence}</span>
                      </div>
                    )}
                  </>
                ) : (
                  <span className="range-empty">No estimate: {a.evidence}</span>
                )}
              </div>
            </div>
          );
        })}
        <div className="range-axis" aria-hidden="true">
          <span />
          <div className="range-axis__ticks">
            {TICKS.map((t) => <span key={t} style={{ left: `${pct(t, MAX)}%` }}>{t}</span>)}
          </div>
        </div>
        <div className="range-axis__title" aria-hidden="true">AQI ({standard === "naqi" ? "India NAQI" : "US EPA"}), indicative</div>
      </div>
    </ChartFrame>
  );
}
