import { Component, type ReactNode } from "react";
import type { ResolvedLocation } from "./types";

export function FinderIdle() {
  return (
    <section className="state" aria-labelledby="finder-idle-title">
      <h2 id="finder-idle-title">Find a ground with cleaner air</h2>
      <p className="muted">
        Enter a place in India, the day and the time you want to play. You'll see nearby grounds ranked by the
        forecast air quality for that window, with how reliable each forecast is.
      </p>
    </section>
  );
}

export function FinderLoading({ label }: { label: string }) {
  return (
    <section className="state" aria-busy="true" aria-live="polite">
      <div className="spinner" aria-hidden="true" />
      <p>Finding grounds near {label}…</p>
    </section>
  );
}

export function FinderError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <section className="state state--error" role="alert">
      <h2>Couldn't search for grounds</h2>
      <p>{message}</p>
      <div className="state__actions">
        <button type="button" className="button" onClick={onRetry}>Try again</button>
      </div>
    </section>
  );
}

export function LocationNotFound({ text }: { text: string }) {
  return (
    <section className="state" role="status">
      <h2>We couldn't find “{text}”</h2>
      <p className="muted">Check the spelling, or try a nearby landmark, area name or PIN code.</p>
    </section>
  );
}

export function LocationChoices({ text, candidates, onPick }: {
  text: string; candidates: ResolvedLocation[]; onPick: (c: ResolvedLocation) => void;
}) {
  return (
    <section className="state" aria-labelledby="finder-choices-title">
      <h2 id="finder-choices-title">Which “{text}” did you mean?</h2>
      <ul className="choices">
        {candidates.map((c) => (
          <li key={`${c.lat},${c.lon}`}>
            <button type="button" className="choice" onClick={() => onPick(c)}>
              <span className="choice__label">{c.label}</span>
              {c.admin_area && <span className="muted small">{c.admin_area}</span>}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function NoGrounds({ radiusKm, wider, onWiden }: { radiusKm: number; wider: number | null; onWiden: (r: number) => void }) {
  return (
    <section className="state" role="status">
      <h2>No grounds found within {radiusKm} km</h2>
      <p className="muted">Try a wider radius or a different location.</p>
      {wider !== null && (
        <div className="state__actions">
          <button type="button" className="button" onClick={() => onWiden(wider)}>Search within {wider} km</button>
        </div>
      )}
    </section>
  );
}

/** Keeps a failed map (chunk or Leaflet error) from taking the result list down with it. */
export class MapBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    if (this.state.failed) {
      return <div className="finder-map finder-map--failed" role="status"><p>The map couldn't load. The list has every ground and its details.</p></div>;
    }
    return this.props.children;
  }
}
