import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, FINDER_DEFAULT_RADIUS, FINDER_HOURS, FINDER_RADII, fetchFinder, fetchPlaces } from "../api";
import { formatKm, formatTime } from "../format";
import { hourLabel, istDayLabel, istToday, startOptions } from "../finderTime";
import type { FinderGround, FinderResponse, PlaceMatch } from "../types";
import { CategoryBadge, Chip, ConfidenceBadge } from "./Badges";

const TZ = "Asia/Kolkata";
const MIN_QUERY = 3;

interface Spot { lat: number; lon: number; label: string }

const KIND_LABEL: Record<FinderGround["kind"], string> = {
  pitch: "Pitch", stadium: "Stadium", sports_centre: "Sports centre", nets: "Practice nets",
};

/**
 * Smart Ground Finder: nearby cricket grounds ranked by the *modelled* forecast for one
 * practice window today (IST). Only today can be chosen and only hours that are still ahead;
 * the API applies the same rules and never recommends a ground with incomplete forecast data.
 */
export function GroundFinder({ nowMs, demo }: { nowMs: number; demo: boolean }) {
  const [spot, setSpot] = useState<Spot | null>(null);
  const [hours, setHours] = useState<number>(2);
  const [start, setStart] = useState<number | null>(null);
  const [radius, setRadius] = useState<number>(FINDER_DEFAULT_RADIUS);
  const [result, setResult] = useState<FinderResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);
  useEffect(() => () => abort.current?.abort(), []);

  const today = istToday(nowMs);
  const options = startOptions(nowMs, hours);
  const chosenStart = start !== null && options.includes(start) ? start : options[0] ?? null;

  if (demo) {
    return (
      <section className="finder card" aria-labelledby="finder-title">
        <h2 id="finder-title" className="finder__title">Find a ground near you</h2>
        <p className="muted">The ground finder searches live map and forecast data, so it isn't part of the offline demo.</p>
      </section>
    );
  }

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!spot || chosenStart === null) return;
    abort.current?.abort();
    const ctl = new AbortController();
    abort.current = ctl;
    setBusy(true);
    setError(null);
    try {
      const r = await fetchFinder({ lat: spot.lat, lon: spot.lon, radiusKm: radius, start: chosenStart, hours, date: today }, ctl.signal);
      if (ctl.signal.aborted) return;
      setResult(r);
    } catch (err) {
      if ((err as Error).name === "AbortError") return;
      setResult(null);
      setError(err instanceof ApiError ? err.message : "Something went wrong while searching.");
    } finally {
      if (!ctl.signal.aborted) setBusy(false);
    }
  };

  return (
    <section className="finder card" aria-labelledby="finder-title">
      <h2 id="finder-title" className="finder__title">Find a ground near you</h2>
      <p className="muted small">
        Cricket grounds around a place you choose, ranked by the air-quality forecast for your practice time today.
      </p>

      <LocationPicker spot={spot} onSpot={(s) => { setSpot(s); setResult(null); }} />

      <form className="finder__form" onSubmit={(e) => void submit(e)}>
        <label className="finder__field">
          <span>Date</span>
          <input type="date" value={today} min={today} max={today} readOnly aria-readonly="true" disabled
                 aria-describedby="finder-date-note" />
          <span id="finder-date-note" className="muted small">Today only ({istDayLabel(nowMs)}, IST)</span>
        </label>

        <div className="finder__field">
          <span id="finder-hours-label">Practice length</span>
          <div className="seg" role="group" aria-labelledby="finder-hours-label">
            {FINDER_HOURS.map((h) => (
              <button key={h} type="button" aria-pressed={hours === h} disabled={startOptions(nowMs, h).length === 0}
                      onClick={() => setHours(h)}>
                {h} h
              </button>
            ))}
          </div>
        </div>

        <label className="finder__field">
          <span>Start (IST)</span>
          <select value={chosenStart ?? ""} disabled={options.length === 0}
                  onChange={(e) => setStart(Number(e.target.value))}>
            {options.length === 0 && <option value="">No times left today</option>}
            {options.map((h) => <option key={h} value={h}>{hourLabel(h)}–{hourLabel(h + hours)}</option>)}
          </select>
        </label>

        <label className="finder__field">
          <span>Search radius</span>
          <select value={radius} onChange={(e) => setRadius(Number(e.target.value))}>
            {FINDER_RADII.map((r) => <option key={r} value={r}>{r} km</option>)}
          </select>
        </label>

        <div className="finder__submit">
          <button type="submit" className="button" disabled={!spot || chosenStart === null || busy}>
            {busy ? "Searching…" : "Find grounds"}
          </button>
          {!spot && <span className="muted small">Choose a place first.</span>}
          {spot && chosenStart === null && (
            <span className="muted small">No {hours}-hour practice slot is left today. The finder only covers today.</span>
          )}
        </div>
      </form>

      <div aria-live="polite" aria-busy={busy}>
        {error && <p className="finder__error" role="alert">Couldn't search: {error}</p>}
        {result && <FinderResults r={result} spot={spot} />}
      </div>
    </section>
  );
}

function LocationPicker({ spot, onSpot }: { spot: Spot | null; onSpot: (s: Spot) => void }) {
  const [text, setText] = useState("");
  const [matches, setMatches] = useState<PlaceMatch[] | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [geoBusy, setGeoBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const search = async (e: FormEvent) => {
    e.preventDefault();
    const q = text.trim().replace(/\s+/g, " ");
    if (q.length < MIN_QUERY) {
      setProblem(`Type at least ${MIN_QUERY} characters.`);
      return;
    }
    setBusy(true);
    setProblem(null);
    try {
      const r = await fetchPlaces(q);
      setMatches(r.places);
      setNote(r.fixture_note ?? null);
    } catch (err) {
      setMatches(null);
      setProblem(err instanceof ApiError ? err.message : "Place search failed.");
    } finally {
      setBusy(false);
    }
  };

  const locate = () => {
    if (!navigator.geolocation) {
      setProblem("This browser can't share its location. Search for a place instead.");
      return;
    }
    setGeoBusy(true);
    setProblem(null);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setGeoBusy(false);
        setMatches(null);
        const acc = Math.round(pos.coords.accuracy);
        onSpot({ lat: pos.coords.latitude, lon: pos.coords.longitude, label: `Your location (within about ${formatKm(acc / 1000)})` });
      },
      (err) => {
        setGeoBusy(false);
        setProblem(err.code === err.PERMISSION_DENIED
          ? "Location permission was denied. Search for a place instead."
          : "Couldn't get your location. Search for a place instead.");
      },
      { enableHighAccuracy: false, timeout: 10_000, maximumAge: 300_000 },
    );
  };

  return (
    <div className="finder__where">
      <form className="finder__search" onSubmit={(e) => void search(e)} role="search">
        <label className="finder__field finder__field--grow">
          <span>Place or landmark</span>
          <input type="search" value={text} onChange={(e) => setText(e.target.value)} maxLength={100}
                 placeholder="e.g. Shivaji Park, Mumbai" autoComplete="off" />
        </label>
        <button type="submit" className="button button--ghost" disabled={busy}>{busy ? "Searching…" : "Search"}</button>
        <button type="button" className="button button--ghost" onClick={locate} disabled={geoBusy}>
          {geoBusy ? "Locating…" : "Use my location"}
        </button>
      </form>
      {problem && <p className="finder__error small" role="alert">{problem}</p>}
      {matches && matches.length === 0 && <p className="muted small">No places in India matched. Try adding the city name.</p>}
      {matches && matches.length > 0 && (
        <div className="finder__matches">
          <span className="muted small">Choose the right one:</span>
          <ul>
            {matches.map((m) => (
              <li key={`${m.label}-${m.lat}-${m.lon}`}>
                <button type="button" className="link-button" onClick={() => { onSpot({ lat: m.lat, lon: m.lon, label: m.label }); setMatches(null); }}>
                  {m.label}
                </button>
              </li>
            ))}
          </ul>
          {note && <p className="muted small">{note}</p>}
        </div>
      )}
      {spot && <p className="finder__spot small">Searching around: <strong>{spot.label}</strong></p>}
    </div>
  );
}

function FinderResults({ r, spot }: { r: FinderResponse; spot: Spot | null }) {
  const win = `${formatTime(r.window.start, TZ)}–${formatTime(r.window.end, TZ)} today`;
  const allAvoid = r.results.length > 0 && r.results.every((g) => g.verdict === "Avoid");
  return (
    <div className="finder__results">
      {r.fixture_note && <div className="banner" role="note"><strong>Made-up data.</strong> {r.fixture_note}</div>}
      <h3 className="finder__heading">
        Grounds for {win}{spot ? <> near {spot.label}</> : null}
      </h3>

      {r.outcome !== "ok" && (
        <p className={r.error ? "finder__error" : "finder__message"} role={r.error ? "alert" : "status"}>{r.message}</p>
      )}

      {r.results.length > 0 && (
        <>
          <p className="finder__label small"><strong>Forecast, not measured:</strong> {r.labels.data}</p>
          {allAvoid && (
            <p className="finder__message small">
              Every ground shown is rated Avoid for this window; they're listed least polluted first.
            </p>
          )}
          <ol className="finder__list">
            {r.results.map((g) => <FinderCard key={`${g.rank}-${g.name}`} g={g} r={r} />)}
          </ol>
        </>
      )}

      <FinderFacts r={r} />
    </div>
  );
}

function FinderCard({ g, r }: { g: FinderGround; r: FinderResponse }) {
  const access = g.access && g.access !== "yes" ? g.access : null;
  return (
    <li>
      <article className="finder-card" aria-label={`${g.rank}. ${g.name}`}>
        <div className="finder-card__head">
          <span className="finder-card__rank" aria-hidden="true">{g.rank}</span>
          <div>
            <h4 className="finder-card__name">{g.name}</h4>
            <p className="muted small">
              {formatKm(g.distance_km)} away · {KIND_LABEL[g.kind]}{g.area && g.named ? ` · ${g.area}` : ""}
              {!g.named && " · no name on the map"}
            </p>
          </div>
        </div>

        <div className="finder-card__air">
          <span className="finder-card__aqi">AQI {g.aqi}</span>
          <CategoryBadge category={g.category} standard={r.aqi_standard} size="sm" />
          <span className="small">{g.verdict}</span>
        </div>
        <p className="muted small">
          Worst hour in the window. Plausible range {g.aqi_low}–{g.aqi_high}.
        </p>

        <div className="ground__chips">
          <ConfidenceBadge label={g.confidence_label} value={g.confidence} />
          <Chip kind="outline" title={r.labels.confidence}>Heuristic</Chip>
          {g.tied_with > 0 && (
            <Chip kind="outline" title={r.labels.tie}>
              Same forecast as {g.tied_with} other ground{g.tied_with === 1 ? "" : "s"}
            </Chip>
          )}
          {access && <Chip kind="outline" title="OpenStreetMap access tag">Access: {access}</Chip>}
        </div>

        <details className="finder-card__hours">
          <summary>Hourly forecast</summary>
          <table className="data-table">
            <caption className="muted small">Modelled forecast hours overlapping your window (they start at half past in IST).</caption>
            <thead><tr><th scope="col">From</th><th scope="col">PM2.5 µg/m³</th><th scope="col">PM10 µg/m³</th><th scope="col">AQI</th></tr></thead>
            <tbody>
              {g.hourly.map((h) => (
                <tr key={h.time}>
                  <th scope="row">{formatTime(h.time, TZ)}</th>
                  <td className="num">{h.pm25.toFixed(1)}</td>
                  <td className="num">{h.pm10.toFixed(1)}</td>
                  <td className="num">{h.aqi}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
        {g.osm_url && (
          <a className="small" href={g.osm_url} target="_blank" rel="noopener noreferrer">View on OpenStreetMap</a>
        )}
      </article>
    </li>
  );
}

function FinderFacts({ r }: { r: FinderResponse }) {
  const c = r.counts;
  return (
    <div className="finder__facts small">
      {c.found > 0 && (
        <p>
          Found {c.found} cricket place{c.found === 1 ? "" : "s"} within {r.search.searched_km ?? r.search.radius_km} km
          {c.shown > 0 && <>; showing {c.shown} of {c.rated} rated</>}
          {c.not_rated > 0 && <>; {c.not_rated} not rated because the forecast is incomplete for this window</>}.
        </p>
      )}
      {r.notes.length > 0 && <ul className="finder__notes">{r.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
      {r.results.length > 0 && <p className="muted">{r.labels.confidence} {r.aqi_method_note}</p>}
      {r.forecast.covers_until && (
        <p className="muted">Forecast data runs until {formatTime(r.forecast.covers_until, TZ)} on {
          new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: TZ }).format(new Date(r.forecast.covers_until))
        } (IST).</p>
      )}
      <p className="finder__attribution muted">
        <a href="https://www.geoapify.com/" target="_blank" rel="noopener noreferrer">Powered by Geoapify</a>
        {" · "}
        <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">© OpenStreetMap contributors</a>
        {" · "}
        Air quality: <a href="https://open-meteo.com/" target="_blank" rel="noopener noreferrer">Open-Meteo.com</a> (CC BY 4.0),
        based on CAMS / Copernicus
      </p>
    </div>
  );
}
