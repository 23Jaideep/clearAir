import type { RecommendationResponse } from "../types";
import { CategoryBadge, Chip } from "./Badges";

const DECISION_TEXT: Record<string, string> = {
  clear: "Clear winner",
  safer_choice: "Safer choice",
  close_call: "Close call",
  only_option: "Only option",
  insufficient_data: "Not enough data",
};

export function Recommendation({ data }: { data: RecommendationResponse }) {
  const { ground, time } = data.recommendation;
  const chosen = data.grounds.find((g) => g.id === ground.ground_id);
  const standard = data.aqi_standard;

  if (!chosen) {
    // No ground has usable measurements: say so first; the forecast is only a hint.
    return (
      <section className="hero hero--muted" aria-labelledby="rec-title">
        <p className="hero__eyebrow">Recommendation</p>
        <h2 id="rec-title" className="hero__title">Not enough measured data to compare grounds</h2>
        {time && (
          <div className="hero__when hero__when--unverified">
            <Chip kind="outline">Forecast only · unverified</Chip>
            <span>The model's cleanest slot is <strong>{time.label}</strong> (AQI ~{time.aqi}), but no station nearby can confirm it.</span>
          </div>
        )}
        <Reasons reasons={ground.reasons} />
      </section>
    );
  }

  return (
    <section className="hero" aria-labelledby="rec-title">
      <p className="hero__eyebrow">Recommendation</p>
      <h2 id="rec-title" className="hero__title">
        Practice at <span className="hero__ground">{chosen.name}</span>
        {time && <> · <span className="hero__time">{time.label}</span></>}
      </h2>
      <div className="hero__meta">
        <Chip kind="accent" title={ground.decision_meaning}>{DECISION_TEXT[ground.decision] ?? ground.decision}</Chip>
        {time && (
          <>
            <span className="hero__aqi">Forecast AQI ~{time.aqi}</span>
            <CategoryBadge category={time.category} standard={standard} />
          </>
        )}
      </div>
      <p className="hero__lede">{ground.headline}</p>
      {time && <p className="hero__advice">{time.advice}</p>}
      <Reasons reasons={ground.reasons} />
    </section>
  );
}

function Reasons({ reasons }: { reasons: string[] }) {
  if (reasons.length === 0) return null;
  return (
    <details className="disclosure hero__why" open>
      <summary>Why</summary>
      <ul className="plain-list">
        {reasons.map((r, i) => <li key={i}>{r}</li>)}
      </ul>
    </details>
  );
}
