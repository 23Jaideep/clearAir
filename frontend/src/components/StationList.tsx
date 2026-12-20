import { ageHours, formatAgo, formatKm, freshnessLabel, REJECTION_REASONS } from "../format";
import type { Rejection, SilentStation, Station } from "../types";

const FRESHNESS_TEXT: Record<string, string> = {
  fresh: "Fresh",
  delayed: "Delayed",
  stale: "Stale",
  expired: "Too old to use",
  missing: "No time",
};

/**
 * Meter list: one row per station, its weight in the estimate as a bar (0-1).
 * "Reported X ago" is recomputed against the live clock, so it keeps ageing on screen.
 */
export function StationList({ stations, silent, hiddenSilent, rejections, nowMs }: {
  stations: Station[]; silent: SilentStation[]; hiddenSilent: number; rejections: Rejection[]; nowMs: number;
}) {
  if (stations.length === 0 && silent.length === 0) {
    return <p className="muted">No monitoring station within range.</p>;
  }
  return (
    <div className="stations">
      <ul className="meter-list" aria-label="Stations used for this ground">
        {stations.map((s) => {
          const live = freshnessLabel(ageHours(s.reported_at, nowMs));
          return (
            <li key={s.station_id} className={`meter-row${s.used ? "" : " meter-row--excluded"}`}>
              <div className="meter-row__top">
                <span className="meter-row__name" title={s.station_name}>{s.station_name}</span>
                <span className="meter-row__figure">{s.used ? `${Math.round(s.weight * 100)}%` : "not used"}</span>
              </div>
              <div className="meter" role="meter" aria-valuemin={0} aria-valuemax={1} aria-valuenow={s.weight}
                   aria-label={`Weight of ${s.station_name} in the estimate`}>
                <span className="meter__fill" style={{ width: `${Math.max(0, Math.min(1, s.weight)) * 100}%` }} />
              </div>
              <div className="meter-row__meta">
                <span>{formatKm(s.distance_km)} away</span>
                <span className={`fresh fresh--${live}`}>
                  <span className="fresh__dot" aria-hidden="true" />
                  {FRESHNESS_TEXT[live]} · reported {formatAgo(s.reported_at, nowMs)}
                </span>
                <span>PM2.5 {s.pm25 ?? "–"}{s.pm10 !== null ? ` · PM10 ${s.pm10}` : ""}</span>
                {s.provider && <span className="muted">{s.provider}{s.is_monitor === false ? " · low-cost sensor" : ""}</span>}
              </div>
              {!s.used && s.excluded_reason && <div className="meter-row__note">Excluded: {s.excluded_reason}</div>}
            </li>
          );
        })}
      </ul>
      {silent.length > 0 && (
        <details className="disclosure">
          <summary>{silent.length} nearby station{silent.length > 1 ? "s have" : " has"} gone quiet</summary>
          <ul className="plain-list">
            {silent.map((s) => (
              <li key={s.station_id}>{s.station_name}, {formatKm(s.distance_km)} away: last reported {formatAgo(s.last_reported_at, nowMs)}</li>
            ))}
          </ul>
        </details>
      )}
      {hiddenSilent > 0 && (
        <p className="muted small">{hiddenSilent} long-silent station{hiddenSilent > 1 ? "s" : ""} (no report in 30+ days) not shown.</p>
      )}
      {rejections.length > 0 && (
        <details className="disclosure">
          <summary>{rejections.length} value{rejections.length > 1 ? "s" : ""} rejected by validation</summary>
          <ul className="plain-list">
            {rejections.map((r, i) => (
              <li key={i}>{r.subject}{r.pollutant ? ` ${r.pollutant.toUpperCase()}` : ""}: {REJECTION_REASONS[r.reason] ?? r.reason} <span className="muted">({r.detail})</span></li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
