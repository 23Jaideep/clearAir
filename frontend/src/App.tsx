import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError, NEARBY_DEFAULT_RADIUS, NEARBY_RADII, SCENARIOS, fetchNearby, fetchRecommendation, nearbyLoaded, type Scenario,
} from "./api";
import { ComparisonChart } from "./components/ComparisonChart";
import { ForecastChart } from "./components/ForecastChart";
import { GroundCard } from "./components/GroundCard";
import { GroundFinder, LocationPicker, type Spot } from "./components/GroundFinder";
import { Header, Toolbar } from "./components/Header";
import { FixtureBanner, Notes } from "./components/Notes";
import { Recommendation } from "./components/Recommendation";
import { LoadError, Loading, Unavailable } from "./components/StatusScreens";
import type { Loaded, NearbyResponse } from "./types";
import { useNow } from "./useNow";

export const REFRESH_MS = 5 * 60_000;

type Theme = "light" | "dark";

/** What the page compares: grounds near a place the visitor chose, or the scheduled Delhi example. */
type Where =
  | { kind: "start" }
  | { kind: "example" }
  | { kind: "place"; spot: Spot; radius: number };

function readWhere(): Where {
  const q = new URLSearchParams(window.location.search);
  const lat = Number(q.get("lat")), lon = Number(q.get("lon")), r = Number(q.get("r"));
  if (q.get("lat") && q.get("lon") && Number.isFinite(lat) && Number.isFinite(lon)) {
    const radius = (NEARBY_RADII as readonly number[]).includes(r) ? r : NEARBY_DEFAULT_RADIUS;
    return { kind: "place", spot: { lat, lon, label: q.get("place") || `${lat.toFixed(3)}, ${lon.toFixed(3)}` }, radius };
  }
  if (q.get("example") === "delhi" || q.get("scenario")) return { kind: "example" };
  return { kind: "start" };
}

function writeWhere(w: Where) {
  const q = new URLSearchParams(window.location.search);
  for (const k of ["lat", "lon", "place", "r", "example"]) q.delete(k);
  if (w.kind === "place") {
    q.set("lat", w.spot.lat.toFixed(5)); q.set("lon", w.spot.lon.toFixed(5));
    // A device location stays out of the URL label; only searched place names are kept.
    if (!w.spot.label.startsWith("Your location")) q.set("place", w.spot.label);
    q.set("r", String(w.radius));
  } else if (w.kind === "example") {
    q.set("example", "delhi");
  } else {
    q.delete("scenario");
  }
  const qs = q.toString();
  window.history.replaceState(null, "", `${window.location.pathname}${qs ? `?${qs}` : ""}`);
}

/** `?scenario=` only matters when a local development API serves fixture data; the deployed API refuses it. */
function readScenario(): Scenario | null {
  const s = new URLSearchParams(window.location.search).get("scenario");
  return s && (SCENARIOS as readonly string[]).includes(s) ? (s as Scenario) : null;
}

function initialTheme(): Theme {
  const saved = localStorage.getItem("clearair-theme");
  if (saved === "light" || saved === "dark") return saved;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export default function App() {
  const [theme, setTheme] = useState<Theme>(initialTheme);
  const [where, setWhereState] = useState<Where>(readWhere);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("clearair-theme", theme);
  }, [theme]);

  const setWhere = (w: Where) => { writeWhere(w); setWhereState(w); };

  return (
    <div className="app">
      <a className="skip-link" href="#main">Skip to the comparison</a>
      <Header theme={theme} onToggleTheme={() => setTheme((t) => (t === "dark" ? "light" : "dark"))} />
      <WherePanel where={where} onWhere={setWhere} />
      {where.kind === "start" && <StartScreen onExample={() => setWhere({ kind: "example" })} />}
      {where.kind === "example" && <ScheduledBoard />}
      {where.kind === "place" && (
        <NearbyBoard key={`${where.spot.lat},${where.spot.lon},${where.radius}`} spot={where.spot} radius={where.radius} />
      )}
      {/* The finder always uses the real clock; useNow re-renders every 30 s. */}
      <GroundFinder nowMs={Date.now()} />
    </div>
  );
}

function WherePanel({ where, onWhere }: { where: Where; onWhere: (w: Where) => void }) {
  const spot = where.kind === "place" ? where.spot : null;
  const radius = where.kind === "place" ? where.radius : NEARBY_DEFAULT_RADIUS;
  return (
    <section className="card where" aria-labelledby="where-title">
      <h2 id="where-title" className="where__title">Where does your team play?</h2>
      <p className="muted small">
        Pick a place in India. We find the cricket grounds near it and compare them using live readings from the
        nearest air-quality stations, weighing each reading by how far away and how old it is.
      </p>
      <LocationPicker spot={spot} spotLabel="Comparing grounds near"
                      onSpot={(s) => onWhere({ kind: "place", spot: s, radius })} />
      <div className="where__row">
        <label className="select">
          <span className="select__label">Grounds within</span>
          <select value={radius} disabled={!spot}
                  onChange={(e) => spot && onWhere({ kind: "place", spot, radius: Number(e.target.value) })}>
            {NEARBY_RADII.map((r) => <option key={r} value={r}>{r} km</option>)}
          </select>
        </label>
        {where.kind !== "example" && (
          <button type="button" className="link-button" onClick={() => onWhere({ kind: "example" })}>
            Or see the worked example: 3 real Delhi grounds
          </button>
        )}
        {where.kind !== "start" && (
          <button type="button" className="link-button" onClick={() => onWhere({ kind: "start" })}>Start over</button>
        )}
      </div>
    </section>
  );
}

function StartScreen({ onExample }: { onExample: () => void }) {
  return (
    <main id="main" className="main">
      <section className="state">
        <h2>Fair comparisons, even when the evidence is uneven</h2>
        <p className="muted">
          One ground may have a monitoring station next door; another only a reading from 8 km away, hours ago.
          Clear Air Window gives every ground a confidence and a plausible AQI range, and won't pick a ground that
          merely looks cleaner on weak evidence. Choose a place above to compare the grounds near it.
        </p>
        <div className="state__actions">
          <button type="button" className="button button--ghost" onClick={onExample}>See the worked example (Delhi)</button>
        </div>
      </section>
    </main>
  );
}

type LoadResult = { loaded: Loaded; nearby?: NearbyResponse } | { empty: NearbyResponse };

/** Shared loading, refreshing and error handling for both data sources. */
function useBoard(load: (signal: AbortSignal) => Promise<LoadResult>) {
  const [result, setResult] = useState<LoadResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);
  const abort = useRef<AbortController | null>(null);

  const run = useCallback(async () => {
    abort.current?.abort();
    const ctl = new AbortController();
    abort.current = ctl;
    setBusy(true);
    try {
      const next = await load(ctl.signal);
      if (ctl.signal.aborted) return;
      setResult(next);
      setError(null);
    } catch (e) {
      if ((e as Error).name === "AbortError") return;
      // Keep showing the last good data, if any; the error is reported alongside it.
      setError(e instanceof ApiError ? e.message : "Something went wrong while loading.");
    } finally {
      if (!ctl.signal.aborted) setBusy(false);
    }
  }, [load]);

  useEffect(() => {
    void run();
    return () => abort.current?.abort();
  }, [run]);

  // Live data goes stale: refetch every 5 minutes.
  useEffect(() => {
    const id = window.setInterval(() => void run(), REFRESH_MS);
    return () => window.clearInterval(id);
  }, [run]);

  return { result, error, busy, run };
}

function ScheduledBoard() {
  const [scenario, setScenario] = useState<Scenario | null>(readScenario);
  const load = useCallback(async (signal: AbortSignal): Promise<LoadResult> =>
    ({ loaded: await fetchRecommendation(scenario, signal) }), [scenario]);
  const board = useBoard(load);
  const chooseScenario = (s: Scenario) => {
    const q = new URLSearchParams(window.location.search);
    q.set("scenario", s);
    window.history.replaceState(null, "", `${window.location.pathname}?${q}`);
    setScenario(s);
  };
  const intro = (
    <div className="banner" role="note">
      <strong>Worked example:</strong> three real grounds in south-east Delhi, collected every 15 minutes. IIIT Delhi has
      a station 0.3 km away; the pitch near the Badarpur border only has stations 3.6 km and more away.
    </div>
  );
  return <Board {...board} scenario={scenario} onScenario={chooseScenario} intro={intro} loadingText="Checking the air near each ground…" />;
}

function NearbyBoard({ spot, radius }: { spot: Spot; radius: number }) {
  const load = useCallback(async (signal: AbortSignal): Promise<LoadResult> => {
    const r = await fetchNearby(spot.lat, spot.lon, radius, signal);
    const loaded = nearbyLoaded(r);
    return loaded ? { loaded, nearby: r } : { empty: r };
  }, [spot, radius]);
  const board = useBoard(load);
  const r = board.result && ("empty" in board.result ? board.result.empty : board.result.nearby);
  const intro = r && r.outcome === "ok" && (
    <p className="muted small">
      {r.message} Station readings are fetched live for this request. {r.search.complete ? "" : `The ground search reached ${r.search.searched_km} km. `}
      {r.search.note}
    </p>
  );
  return (
    <Board {...board} scenario={null} onScenario={() => {}} intro={intro || null}
           loadingText={`Finding cricket grounds near ${spot.label} and reading the nearest stations… (this takes a few seconds)`}
           credit={r?.search.attribution} />
  );
}

function Board({ result, error, busy, run, scenario, onScenario, intro, loadingText, credit }: {
  result: LoadResult | null; error: string | null; busy: boolean; run: () => Promise<void>;
  scenario: Scenario | null; onScenario: (s: Scenario) => void; intro: React.ReactNode; loadingText: string; credit?: string;
}) {
  const loaded = result && "loaded" in result ? result.loaded : null;
  const empty = result && "empty" in result ? result.empty : null;
  const nowMs = useNow(loaded?.clockOffsetMs ?? 0);
  const data = loaded?.data;

  return (
    <>
      <Toolbar loaded={loaded} scenario={scenario} onScenario={onScenario} onRefresh={() => void run()}
               refreshing={busy && !!result} nowMs={nowMs} />
      <main id="main" className={`main${busy && result ? " is-refreshing" : ""}`} aria-busy={busy}>
        {!result && busy && <Loading text={loadingText} />}
        {!result && !busy && error && <LoadError message={error} onRetry={() => void run()} />}
        {result && error && (
          <div className="banner banner--error" role="alert">
            Couldn't refresh: {error}{data && <> Showing data from {new Date(data.generated_at).toLocaleTimeString("en-GB", { timeZone: data.timezone, hour: "2-digit", minute: "2-digit" })}.</>}
          </div>
        )}
        {empty && (
          <section className={`state${empty.outcome === "no_grounds" ? "" : " state--error"}`} role={empty.outcome === "no_grounds" ? "status" : "alert"}>
            <h2>{empty.outcome === "no_grounds" ? "No cricket grounds found nearby" : "The ground search is unavailable"}</h2>
            <p>{empty.message}</p>
            {empty.outcome !== "no_grounds" && (
              <div className="state__actions"><button type="button" className="button" onClick={() => void run()}>Try again</button></div>
            )}
          </section>
        )}
        {data && intro}
        {data && <FixtureBanner notes={data.notes} />}
        {data && data.status === "unavailable" && <Unavailable data={data} onRetry={() => void run()} />}
        {data && data.status !== "unavailable" && <Dashboard loaded={loaded!} nowMs={nowMs} />}
      </main>
      {data && <Notes notes={data.notes} />}
      {credit && <p className="muted small">{credit}</p>}
    </>
  );
}

function Dashboard({ loaded, nowMs }: { loaded: Loaded; nowMs: number }) {
  const data = loaded.data;
  const rec = data.recommendation;
  const standard = data.aqi_standard;
  const chosenId = rec.ground.ground_id;
  const ranking = rec.ground.ranking;
  const byId = new Map(rec.ground.assessments.map((a) => [a.ground_id, a]));

  // Forecast shown for the ground the time was chosen for; otherwise the first with a forecast.
  const fcGround = data.grounds.find((g) => g.id === rec.time?.ground_id && g.forecast.hourly?.length)
    ?? data.grounds.find((g) => g.forecast.hourly?.length);
  const fcBest = fcGround && rec.time?.ground_id === fcGround.id ? rec.time : fcGround?.windows[0] ?? null;
  const ordered = [...data.grounds].sort((a, b) => rankOf(ranking, a.id) - rankOf(ranking, b.id));
  // Only an API serving stored data keeps station history (fixture/live would answer "history_unavailable").
  const historyTimeZone = loaded.source === "api" && data.data_mode === "stored" ? data.timezone : null;

  return (
    <>
      <Recommendation data={data} />

      <div className="charts">
        <ComparisonChart assessments={rec.ground.assessments} ranking={ranking} chosenId={chosenId} standard={standard} />
        {fcGround ? (
          <ForecastChart hourly={fcGround.forecast.hourly!} best={fcBest} timeZone={data.timezone} standard={standard}
                         nowMs={nowMs} calibration={fcBest?.calibration ?? fcGround.forecast.hourly![0].calibration}
                         groundName={fcGround.name} />
        ) : (
          <section className="chart chart--empty"><h3 className="chart__title">Forecast</h3><p className="muted">No forecast is available.</p></section>
        )}
      </div>

      <h2 className="section-label section-label--lg">Grounds</h2>
      <div className="grounds">
        {ordered.map((g, i) => (
          <GroundCard key={g.id} ground={g} assessment={byId.get(g.id)} chosen={g.id === chosenId} rank={i}
                      standard={standard} nowMs={nowMs} historyTimeZone={historyTimeZone} />
        ))}
      </div>
    </>
  );
}

function rankOf(ranking: string[], id: string): number {
  const i = ranking.indexOf(id);
  return i === -1 ? Number.MAX_SAFE_INTEGER : i;
}
