import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CategoryBadge } from "../components/Badges";
import { formatAgo } from "../format";
import { useNow } from "../useNow";
import { createMockClient, FinderError as FinderClientError, type FinderClient } from "./client";
import {
  FinderError, FinderIdle, FinderLoading, LocationChoices, LocationNotFound, MapBoundary, NoGrounds,
} from "./FinderStates";
import { defaultForm, formatWindow, hasForecast, nextRadius, sortGrounds, validateForm, type FormValues, type SortKey } from "./logic";
import { MOCK_SCENARIOS, MOCK_SCENARIO_LABELS, type MockScenario } from "./mock";
import { ResultCard } from "./ResultCard";
import { SearchForm } from "./SearchForm";
import "./finder.css";
import type { FinderSearchRequest, FinderSearchResponse, ResolvedLocation } from "./types";

const GroundMap = lazy(() => import("./GroundMap"));

type Phase =
  | { kind: "idle" }
  | { kind: "loading"; label: string }
  | { kind: "done"; res: FinderSearchResponse }
  | { kind: "error"; message: string };

function readUrl(nowMs: number): { form: FormValues; auto: boolean; scenario: MockScenario } {
  const q = new URLSearchParams(window.location.search);
  const d = defaultForm(nowMs);
  const r = Number(q.get("r"));
  const form: FormValues = {
    location: q.get("q") ?? d.location,
    date: q.get("date") ?? d.date,
    start: q.get("start") ?? d.start,
    end: q.get("end") ?? d.end,
    radius: Number.isFinite(r) && r > 0 ? r : d.radius,
  };
  const s = q.get("mock");
  const scenario = s && (MOCK_SCENARIOS as readonly string[]).includes(s) ? (s as MockScenario) : "results";
  return { form, auto: !!q.get("q") && Object.keys(validateForm(form, nowMs)).length === 0, scenario };
}

function writeUrl(f: FormValues, scenario: MockScenario) {
  const q = new URLSearchParams(window.location.search);
  q.set("view", "finder");
  q.set("q", f.location); q.set("date", f.date); q.set("start", f.start); q.set("end", f.end); q.set("r", String(f.radius));
  q.set("mock", scenario);
  window.history.replaceState(null, "", `${window.location.pathname}?${q}`);
}

export function GroundFinder({ client: injected }: { client?: FinderClient }) {
  const nowMs = useNow(0);
  const [initial] = useState(() => readUrl(Date.now()));
  const [scenario, setScenario] = useState<MockScenario>(initial.scenario);
  const scenarioRef = useRef(scenario);
  scenarioRef.current = scenario;
  const client = useMemo(() => injected ?? createMockClient(() => scenarioRef.current), [injected]);

  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const [form, setForm] = useState<FormValues>(initial.form);
  const [formKey, setFormKey] = useState(0); // remount the form when values change from outside (widen)
  const [lastReq, setLastReq] = useState<FinderSearchRequest | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [sort, setSort] = useState<SortKey>("rank");
  const [pane, setPane] = useState<"list" | "map">("list");
  const abort = useRef<AbortController | null>(null);
  const cardRefs = useRef(new Map<string, HTMLElement>());

  const run = useCallback(async (req: FinderSearchRequest) => {
    abort.current?.abort();
    const ctl = new AbortController();
    abort.current = ctl;
    setLastReq(req);
    setSelectedId(null);
    setPhase({ kind: "loading", label: "text" in req.location ? req.location.text : req.location.label });
    try {
      const res = await client.search(req, ctl.signal);
      if (!ctl.signal.aborted) setPhase({ kind: "done", res });
    } catch (e) {
      if ((e as Error).name === "AbortError") return;
      setPhase({ kind: "error", message: e instanceof FinderClientError ? e.message : "Something went wrong while searching." });
    }
  }, [client]);

  const search = useCallback((f: FormValues) => {
    setForm(f);
    writeUrl(f, scenarioRef.current);
    void run({ location: { text: f.location }, date: f.date, start: f.start, end: f.end, radius_km: f.radius });
  }, [run]);

  useEffect(() => {
    if (initial.auto) search(initial.form);
    return () => abort.current?.abort();
  }, [initial, search]);

  const pick = (c: ResolvedLocation) => {
    if (!lastReq) return;
    void run({ ...lastReq, location: { lat: c.lat, lon: c.lon, label: c.label } });
  };

  const widen = (radius: number) => {
    if (!lastReq) return;
    const f = { ...form, radius };
    setForm(f);
    setFormKey((k) => k + 1);
    writeUrl(f, scenarioRef.current);
    void run({ ...lastReq, radius_km: radius });
  };

  const selectFromMap = (id: string) => {
    setSelectedId(id);
    setPane("list");
    cardRefs.current.get(id)?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
  };

  const chooseScenario = (s: MockScenario) => {
    setScenario(s);
    scenarioRef.current = s;
    if (lastReq) { writeUrl(form, s); void run(lastReq); }
  };

  return (
    <div className="finder-preview">
      <div className="toolbar" role="toolbar" aria-label="Sample data controls">
        <span className="mode mode--fixture">Sample data (mock)</span>
        <label className="select">
          <span className="select__label">Mock scenario</span>
          <select value={scenario} onChange={(e) => chooseScenario(e.target.value as MockScenario)}>
            {MOCK_SCENARIOS.map((s) => <option key={s} value={s}>{MOCK_SCENARIO_LABELS[s]}</option>)}
          </select>
        </label>
      </div>

      <SearchForm key={formKey} initial={form} nowMs={nowMs} busy={phase.kind === "loading"} onSearch={search} />

      <div className="finder-body">
        {phase.kind === "idle" && <FinderIdle />}
        {phase.kind === "loading" && <FinderLoading label={phase.label} />}
        {phase.kind === "error" && <FinderError message={phase.message} onRetry={() => lastReq && void run(lastReq)} />}
        {phase.kind === "done" && (
          <Results res={phase.res} nowMs={nowMs} sort={sort} onSort={setSort} pane={pane} onPane={setPane}
                   selectedId={selectedId} onSelectCard={setSelectedId} onSelectMarker={selectFromMap}
                   onPick={pick} onWiden={widen} cardRefs={cardRefs.current} />
        )}
      </div>
    </div>
  );
}

function Results({ res, nowMs, sort, onSort, pane, onPane, selectedId, onSelectCard, onSelectMarker, onPick, onWiden, cardRefs }: {
  res: FinderSearchResponse; nowMs: number; sort: SortKey; onSort: (s: SortKey) => void;
  pane: "list" | "map"; onPane: (p: "list" | "map") => void; selectedId: string | null;
  onSelectCard: (id: string) => void; onSelectMarker: (id: string) => void;
  onPick: (c: ResolvedLocation) => void; onWiden: (r: number) => void; cardRefs: Map<string, HTMLElement>;
}) {
  const q = res.query;
  const text = q.text ?? q.resolved?.label ?? "that place";
  if (res.status === "location_not_found") return <LocationNotFound text={text} />;
  if (res.status === "ambiguous_location") return <LocationChoices text={text} candidates={res.candidates ?? []} onPick={onPick} />;

  const banner = res.mock && (
    <div className="banner" role="note">
      <strong>Sample data.</strong> These grounds, places and pollution values are made up to demonstrate the design. They are not real.
    </div>
  );
  if (res.grounds.length === 0) return <>{banner}<NoGrounds radiusKm={q.radius_km} wider={nextRadius(q.radius_km)} onWiden={onWiden} /></>;

  const ordered = sortGrounds(res.grounds, sort);
  const missing = res.grounds.filter((g) => !hasForecast(g)).length;
  const categories = [...new Set(res.grounds.filter(hasForecast).map((g) => g.forecast.aqi_category).filter((c): c is string => !!c))];

  return (
    <>
      {banner}
      <div className="finder-summary">
        <h2 className="finder-summary__title">
          {res.grounds.length} {res.grounds.length === 1 ? "ground" : "grounds"} within {q.radius_km} km of {q.resolved?.label ?? text}
        </h2>
        <p className="muted small">
          Forecast for {formatWindow(q.date, q.start, q.end, nowMs)} · updated {formatAgo(res.generated_at, nowMs)}
        </p>
      </div>

      {missing > 0 && (
        <div className="banner banner--warn" role="status">
          {missing === res.grounds.length
            ? "No forecast is available for any of these grounds, so they are not ranked. They're listed by distance."
            : `No forecast for ${missing} of ${res.grounds.length} grounds. Those are not ranked and are listed last.`}
        </div>
      )}
      {res.notices.length > 0 && <ul className="warn-list">{res.notices.map((n) => <li key={n}>{n}</li>)}</ul>}

      <div className="finder-controls">
        <div className="segmented" role="group" aria-label="Sort grounds">
          <button type="button" aria-pressed={sort === "rank"} onClick={() => onSort("rank")}>Recommended</button>
          <button type="button" aria-pressed={sort === "distance"} onClick={() => onSort("distance")}>Nearest</button>
        </div>
        <div className="segmented finder-pane-toggle" role="group" aria-label="Show">
          <button type="button" aria-pressed={pane === "list"} onClick={() => onPane("list")}>List</button>
          <button type="button" aria-pressed={pane === "map"} onClick={() => onPane("map")}>Map</button>
        </div>
      </div>

      <div className="finder-results" data-pane={pane}>
        <ol className="finder-list" aria-label="Grounds">
          {ordered.map((g) => (
            <li key={g.id}>
              <ResultCard ground={g} standard={res.aqi_standard} selected={g.id === selectedId} nowMs={nowMs}
                          onSelect={() => onSelectCard(g.id)}
                          ref={(el) => { if (el) cardRefs.set(g.id, el); else cardRefs.delete(g.id); }} />
            </li>
          ))}
        </ol>
        <div className="finder-side">
          {q.resolved && (
            <MapBoundary>
              <Suspense fallback={<div className="finder-map finder-map--loading" role="status"><p className="muted">Loading map…</p></div>}>
                <GroundMap centre={q.resolved} grounds={res.grounds} radiusKm={q.radius_km} standard={res.aqi_standard}
                           selectedId={selectedId} onSelect={onSelectMarker} visible={pane === "map"} />
              </Suspense>
            </MapBoundary>
          )}
          <div className="map-legend" aria-label="Map key">
            <span className="muted small">Marker number = rank. Colour = forecast category:</span>
            {categories.map((c) => <CategoryBadge key={c} category={c} standard={res.aqi_standard} size="sm" />)}
            {missing > 0 && <span className="map-legend__none small"><span className="map-pin map-pin--unknown map-pin--legend" aria-hidden="true">?</span>No forecast</span>}
          </div>
          {res.attribution.length > 0 && <p className="muted small">{res.attribution.join(" ")}</p>}
        </div>
      </div>
    </>
  );
}
