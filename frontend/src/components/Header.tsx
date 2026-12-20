import { SCENARIOS, SCENARIO_LABELS, type Scenario } from "../api";
import { formatAgo } from "../format";
import type { Loaded } from "../types";

export function Header({ theme, onToggleTheme }: { theme: "light" | "dark"; onToggleTheme: () => void }) {
  return (
    <header className="topbar">
      <div className="topbar__brand">
        <svg width="28" height="28" viewBox="0 0 32 32" aria-hidden="true" className="logo">
          <circle cx="16" cy="16" r="14" className="logo__ring" />
          <path d="M7 19c3-2 5-2 8 0s5 2 10 0M7 13c3-2 5-2 8 0s5 2 10 0" className="logo__waves" />
        </svg>
        <div>
          <h1 className="topbar__title">Clear Air Window</h1>
          <p className="topbar__sub">Where and when to practise cricket during winter smog</p>
        </div>
      </div>
      <button type="button" className="icon-button" onClick={onToggleTheme} aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}>
        {theme === "dark" ? "☀" : "☾"}
      </button>
    </header>
  );
}

/** One filter row above everything it scopes. Scenario choice only exists for fixture/demo data. */
export function Toolbar({ loaded, scenario, onScenario, onRefresh, refreshing, nowMs }: {
  loaded: Loaded | null; scenario: Scenario | null; onScenario: (s: Scenario) => void;
  onRefresh: () => void; refreshing: boolean; nowMs: number;
}) {
  const mode = loaded?.source === "demo" ? "demo" : loaded?.data.data_mode;
  const canPick = mode === "fixture" || mode === "demo";
  const current = scenario ?? (loaded?.data.scenario as Scenario | undefined) ?? "hard_part";
  return (
    <div className="toolbar" role="toolbar" aria-label="Data controls">
      {canPick && (
        <label className="select">
          <span className="select__label">Scenario</span>
          <select value={current} onChange={(e) => onScenario(e.target.value as Scenario)}>
            {SCENARIOS.map((s) => <option key={s} value={s}>{SCENARIO_LABELS[s]}</option>)}
          </select>
        </label>
      )}
      <span className={`mode mode--${mode ?? "unknown"}`}>
        {mode === "live" ? "Live data" : mode === "stored" ? "Live data (collected on a schedule)" : mode === "fixture" ? "Fixture data (made up)" : mode === "demo" ? "Offline demo (recorded)" : "…"}
      </span>
      {loaded && (
        <span className="muted small" aria-live="polite">
          {loaded.source === "demo" ? "Recorded" : "Updated"} {formatAgo(loaded.data.generated_at, nowMs)}
        </span>
      )}
      {loaded?.data.data_mode === "stored" && (
        <span className="muted small">
          {loaded.data.last_ingest?.at
            ? <>Collected {formatAgo(loaded.data.last_ingest.at, nowMs)}{loaded.data.last_ingest.providers_ok === false ? " (some sources failed)" : ""}</>
            : "Not collected yet"}
        </span>
      )}
      {loaded?.source === "api" && (
        <button type="button" className="button button--ghost button--sm" onClick={onRefresh} disabled={refreshing}>
          {refreshing ? "Refreshing…" : "Refresh"}
        </button>
      )}
    </div>
  );
}
