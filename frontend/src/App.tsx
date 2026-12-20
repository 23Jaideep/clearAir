import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, SCENARIOS, fetchRecommendation, loadDemo, type Scenario } from "./api";
import { ComparisonChart } from "./components/ComparisonChart";
import { ForecastChart } from "./components/ForecastChart";
import { GroundCard } from "./components/GroundCard";
import { GroundFinder } from "./components/GroundFinder";
import { Header, Toolbar } from "./components/Header";
import { FixtureBanner, Notes } from "./components/Notes";
import { Recommendation } from "./components/Recommendation";
import { LoadError, Loading, Unavailable } from "./components/StatusScreens";
import type { Loaded } from "./types";
import { useNow } from "./useNow";
import { GroundFinder as GroundFinderPreview } from "./finder/GroundFinder";

export const REFRESH_MS = 5 * 60_000;

type Theme = "light" | "dark";

function readParams(): { demo: boolean; scenario: Scenario | null } {
  const q = new URLSearchParams(window.location.search);
  const s = q.get("scenario");
  return {
    demo: q.get("demo") === "1",
    scenario: s && (SCENARIOS as readonly string[]).includes(s) ? (s as Scenario) : null,
  };
}

function initialTheme(): Theme {
  const saved = localStorage.getItem("clearair-theme");
  if (saved === "light" || saved === "dark") return saved;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

type View = "dashboard" | "finder";

function readView(): View {
  return new URLSearchParams(window.location.search).get("view") === "finder" ? "finder" : "dashboard";
}

export default function App() {
  const [theme, setTheme] = useState<Theme>(initialTheme);
  const [view, setView] = useState<View>(readView);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("clearair-theme", theme);
  }, [theme]);

  const chooseView = (v: View) => {
    const q = new URLSearchParams(window.location.search);
    if (v === "finder") q.set("view", "finder"); else q.delete("view");
    const qs = q.toString();
    window.history.replaceState(null, "", `${window.location.pathname}${qs ? `?${qs}` : ""}`);
    setView(v);
  };

  return (
    <div className="app">
      <a className="skip-link" href="#main">{view === "finder" ? "Skip to ground search" : "Skip to recommendation"}</a>
      <Header theme={theme} onToggleTheme={() => setTheme((t) => (t === "dark" ? "light" : "dark"))} />
      <ViewTabs view={view} onView={chooseView} />
      {view === "finder"
        ? <main id="main" className="main"><GroundFinderPreview /></main>
        : <AirDashboard />}
    </div>
  );
}

function ViewTabs({ view, onView }: { view: View; onView: (v: View) => void }) {
  return (
    <nav className="view-tabs" aria-label="Views">
      <button type="button" className="view-tab" aria-current={view === "dashboard" ? "page" : undefined} onClick={() => onView("dashboard")}>
        Compare our grounds
      </button>
      <button type="button" className="view-tab" aria-current={view === "finder" ? "page" : undefined} onClick={() => onView("finder")}>
        Find a ground <span className="chip chip--outline">Preview</span>
      </button>
    </nav>
  );
}

function AirDashboard() {
  const [{ demo, scenario }, setParams] = useState(readParams);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);
  const abort = useRef<AbortController | null>(null);
  const nowMs = useNow(loaded?.clockOffsetMs ?? 0);

  const load = useCallback(async () => {
    abort.current?.abort();
    const ctl = new AbortController();
    abort.current = ctl;
    setBusy(true);
    try {
      const next = demo ? await loadDemo(scenario ?? "hard_part") : await fetchRecommendation(scenario, ctl.signal);
      if (ctl.signal.aborted) return;
      setLoaded(next);
      setError(null);
    } catch (e) {
      if ((e as Error).name === "AbortError") return;
      // Keep showing the last good data, if any; the error is reported alongside it.
      setError(e instanceof ApiError ? e.message : "Something went wrong while loading.");
    } finally {
      if (!ctl.signal.aborted) setBusy(false);
    }
  }, [demo, scenario]);

  useEffect(() => {
    void load();
    return () => abort.current?.abort();
  }, [load]);

  // Live data goes stale: refetch every 5 minutes (demo snapshots never change).
  useEffect(() => {
    if (demo) return;
    const id = window.setInterval(() => void load(), REFRESH_MS);
    return () => window.clearInterval(id);
  }, [demo, load]);

  const chooseScenario = (s: Scenario) => {
    const q = new URLSearchParams(window.location.search);
    q.set("scenario", s);
    window.history.replaceState(null, "", `${window.location.pathname}?${q}`);
    setParams((p) => ({ ...p, scenario: s }));
  };

  const demoHref = `?demo=1${scenario ? `&scenario=${scenario}` : ""}`;
  const data = loaded?.data;

  return (
    <>
      <Toolbar loaded={loaded} scenario={scenario} onScenario={chooseScenario} onRefresh={() => void load()}
               refreshing={busy && !!loaded} nowMs={nowMs} />

      <main id="main" className={`main${busy && loaded ? " is-refreshing" : ""}`} aria-busy={busy}>
        {!data && busy && <Loading />}
        {!data && !busy && error && <LoadError message={error} onRetry={() => void load()} demoHref={demoHref} />}
        {data && error && (
          <div className="banner banner--error" role="alert">
            Couldn't refresh: {error} Showing data from {new Date(data.generated_at).toLocaleTimeString("en-GB", { timeZone: data.timezone, hour: "2-digit", minute: "2-digit" })}.
          </div>
        )}
        {data && <FixtureBanner notes={data.notes} />}
        {data && data.status === "unavailable" && <Unavailable data={data} onRetry={() => void load()} />}
        {data && data.status !== "unavailable" && <Dashboard loaded={loaded!} nowMs={nowMs} />}
      </main>

      {/* The finder always uses the real clock (not a demo snapshot's); useNow re-renders every 30 s. */}
      <GroundFinder nowMs={Date.now()} demo={demo} />

      {data && <Notes notes={data.notes} />}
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
  // Only an API serving stored data keeps station history (fixture/live/demo would answer "history_unavailable").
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
