import { forwardRef } from "react";
import { CategoryBadge, Chip } from "../components/Badges";
import { formatAgo, formatKm, freshnessLabel, ageHours, PROVIDER_ERRORS } from "../format";
import { formatEstimate, hasForecast } from "./logic";
import type { AqiStandard, Estimate, FinderGround, Reliability } from "./types";

const LEVEL_STEPS: Record<Reliability["level"], number> = { high: 3, medium: 2, low: 1, unknown: 0 };
const LEVEL_TEXT: Record<Reliability["level"], string> = {
  high: "High reliability", medium: "Medium reliability", low: "Low reliability", unknown: "Reliability unknown",
};

/** Reliability is ordinal evidence strength, not good/bad: one ink with filled pips (like ConfidenceBadge). */
export function ReliabilityBadge({ level }: { level: Reliability["level"] }) {
  const n = LEVEL_STEPS[level];
  return (
    <span className="confidence" aria-label={LEVEL_TEXT[level]}>
      <span className="pips" aria-hidden="true">
        {[0, 1, 2].map((i) => <span key={i} className={i < n ? "pip pip--on" : "pip"} />)}
      </span>
      <span aria-hidden="true">{LEVEL_TEXT[level]}</span>
    </span>
  );
}

function Pollutant({ label, estimate }: { label: string; estimate: Estimate | null }) {
  const f = formatEstimate(estimate);
  return (
    <div className="pm">
      <span className="pm__label">{label}</span>
      {f ? (
        <span className="pm__value num">
          {f.value} <span className="pm__unit">µg/m³</span>
          <span className="pm__range"> range {f.range}</span>
        </span>
      ) : (
        <span className="pm__missing">No forecast</span>
      )}
    </div>
  );
}

export const ResultCard = forwardRef<HTMLElement, {
  ground: FinderGround; standard: AqiStandard; selected: boolean; nowMs: number; onSelect: () => void;
}>(function ResultCard({ ground: g, standard, selected, nowMs, onSelect }, ref) {
  const fc = g.forecast;
  const withForecast = hasForecast(g);
  const issuedFresh = freshnessLabel(ageHours(fc.issued_at, nowMs));
  const headingId = `ground-${g.id}-name`;

  return (
    <article ref={ref} className={`card result${selected ? " result--selected" : ""}`} aria-labelledby={headingId}
             data-ground-id={g.id}>
      <div className="result__head">
        <span className={`result__rank${g.rank === null ? " result__rank--none" : ""}`}
              aria-label={g.rank === null ? "Not ranked" : `Rank ${g.rank}`}>
          {g.rank ?? "–"}
        </span>
        <div className="result__title">
          <h3 className="ground__name" id={headingId}>
            <button type="button" className="result__select" onClick={onSelect} aria-pressed={selected}>
              {g.name}
            </button>
          </h3>
          <div className="ground__chips">
            {g.sport_types.map((s) => <Chip key={s} kind="outline">{s}</Chip>)}
            <Chip>{formatKm(g.distance_km)} away</Chip>
          </div>
        </div>
      </div>

      {withForecast ? (
        <>
          <div className="result__aqi">
            <CategoryBadge category={fc.aqi_category} standard={standard} />
            {fc.status === "partial" && <span className="muted small">Partial forecast</span>}
          </div>
          <div className="pm-row">
            <Pollutant label="PM2.5" estimate={fc.pm25} />
            <Pollutant label="PM10" estimate={fc.pm10} />
          </div>
          {fc.summary && <p className="result__summary">{fc.summary}</p>}
        </>
      ) : (
        <div className="tile result__nodata" role="note">
          <p className="tile__empty">No forecast for this window</p>
          <p className="tile__sub">
            {fc.error_code ? `Unavailable: ${PROVIDER_ERRORS[fc.error_code] ?? fc.error_code}.` : "Unavailable."}{" "}
            Not ranked. Missing data is not treated as clean air.
          </p>
        </div>
      )}

      {g.recommendation_reason && <p className="result__reason"><strong>Why: </strong>{g.recommendation_reason}</p>}

      <div className="result__foot">
        <ReliabilityBadge level={g.reliability.level} />
        {fc.issued_at && (
          <span className={`fresh fresh--${issuedFresh} small muted`}>
            <span className="fresh__dot" aria-hidden="true" />Forecast issued {formatAgo(fc.issued_at, nowMs)}
          </span>
        )}
      </div>
      {g.reliability.reasons.length > 0 && (
        <ul className="result__reasons" aria-label="Reliability details">
          {g.reliability.reasons.map((r) => <li key={r}>{r}</li>)}
        </ul>
      )}
    </article>
  );
});
