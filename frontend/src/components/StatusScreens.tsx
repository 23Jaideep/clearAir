import { PROVIDER_ERRORS } from "../format";
import type { RecommendationResponse } from "../types";

export function Loading() {
  return (
    <section className="state" aria-busy="true" aria-live="polite">
      <div className="spinner" aria-hidden="true" />
      <p>Checking the air near each ground…</p>
    </section>
  );
}

export function LoadError({ message, onRetry, demoHref }: { message: string; onRetry: () => void; demoHref: string }) {
  return (
    <section className="state state--error" role="alert">
      <h2>Couldn't load air-quality data</h2>
      <p>{message}</p>
      <p className="muted">If you're running locally, start the API with <code>python backend/scripts/dev_server.py</code>.</p>
      <div className="state__actions">
        <button type="button" className="button" onClick={onRetry}>Try again</button>
        <a className="button button--ghost" href={demoHref}>Open the offline demo</a>
      </div>
    </section>
  );
}

export function Unavailable({ data, onRetry }: { data: RecommendationResponse; onRetry: () => void }) {
  const codes = new Set<string>();
  for (const g of data.grounds) {
    if (!g.measured.status.ok && g.measured.status.error_code) codes.add(g.measured.status.error_code);
    if (!g.forecast.status.ok && g.forecast.status.error_code) codes.add(g.forecast.status.error_code);
  }
  return (
    <section className="state state--error" role="alert">
      <h2>Air-quality data is unavailable right now</h2>
      <p>
        Neither station measurements nor the forecast could be fetched
        {codes.size > 0 && <> ({[...codes].map((c) => PROVIDER_ERRORS[c] ?? c).join("; ")})</>}.
        Nothing is shown rather than out-of-date or invented numbers.
      </p>
      <div className="state__actions">
        <button type="button" className="button" onClick={onRetry}>Try again</button>
      </div>
    </section>
  );
}
