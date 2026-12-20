import { PROVIDER_ERRORS } from "../format";
import type { Assessment, Ground } from "../types";
import { CategoryBadge, Chip, ConfidenceBadge } from "./Badges";
import { StationList } from "./StationList";

export function GroundCard({ ground, assessment, chosen, rank, standard, nowMs, historyTimeZone = null }: {
  ground: Ground; assessment: Assessment | undefined; chosen: boolean; rank: number;
  standard: "naqi" | "us_epa"; nowMs: number;
  /** Set when station history is available (stored data from the API). */
  historyTimeZone?: string | null;
}) {
  const m = ground.measured;
  const best = ground.windows[0];
  // e.g. "refresh failing (rate_limited) …; showing data collected 40 min ago": never hide that data is old.
  const warnings = [...m.status.warnings, ...ground.forecast.status.warnings];
  return (
    <article className={`card ground${chosen ? " ground--chosen" : ""}`} aria-labelledby={`g-${ground.id}`}>
      <header className="ground__head">
        <div>
          <h3 id={`g-${ground.id}`} className="ground__name">{ground.name}</h3>
          <div className="ground__chips">
            {chosen && <Chip kind="accent">Recommended</Chip>}
            {!chosen && rank > 0 && <Chip kind="outline">Option {rank + 1}</Chip>}
            <Chip title={ground.note ?? undefined}>{ground.ground_type === "real" ? "Real ground" : "Sample ground"}</Chip>
          </div>
        </div>
      </header>

      <section className="tile" aria-label="Measured air now">
        <div className="tile__label">Measured air now</div>
        {assessment?.has_data && assessment.aqi !== null ? (
          <>
            <div className="tile__value-row">
              <span className="tile__value">{assessment.aqi}</span>
              <span className="tile__unit">AQI</span>
              <CategoryBadge category={assessment.category} standard={standard} />
            </div>
            <div className="tile__sub">
              Plausibly {assessment.aqi_low}–{assessment.aqi_high} · PM2.5 {m.pm25 ?? "–"} µg/m³
            </div>
          </>
        ) : (
          <div className="tile__empty">
            No estimate{!m.status.ok && m.status.error_code ? `: ${PROVIDER_ERRORS[m.status.error_code] ?? m.status.error_code}` : ""}
          </div>
        )}
        <div className="tile__conf">
          <ConfidenceBadge label={m.confidence_label} value={m.confidence} />
          {assessment && <span className="muted small">{assessment.evidence}</span>}
        </div>
        {warnings.length > 0 && (
          <ul className="warn-list" aria-label="Data warnings">
            {warnings.map((w, i) => <li key={i}>{w}</li>)}
          </ul>
        )}
      </section>

      <section aria-label="Stations">
        <h4 className="section-label">Stations ({m.stations_used} used)</h4>
        {m.status.ok ? (
          <StationList stations={ground.stations} silent={ground.silent_stations} hiddenSilent={ground.silent_stations_hidden}
                       rejections={ground.rejections} nowMs={nowMs} historyTimeZone={historyTimeZone} />
        ) : (
          // Not "no station nearby": we simply couldn't ask. Say which.
          <p className="muted">Station data unavailable: {PROVIDER_ERRORS[m.status.error_code ?? ""] ?? m.status.error_code ?? "unknown error"}.</p>
        )}
      </section>

      <footer className="ground__foot">
        {best ? (
          <span>Best window here: <strong>{best.label}</strong> · forecast AQI {best.aqi ?? "–"} ({best.confidence_label.toLowerCase()} confidence)</span>
        ) : (
          <span className="muted">{ground.forecast.status.ok ? "No forecast window inside practice hours." : "Forecast unavailable."}</span>
        )}
      </footer>
    </article>
  );
}
