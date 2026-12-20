import type { Loaded, RecommendationResponse, StationHistory } from "./types";

export const SCENARIOS = ["hard_part", "no_data", "disagreeing_stations", "all_stale", "provider_down"] as const;
export type Scenario = (typeof SCENARIOS)[number];

export const SCENARIO_LABELS: Record<Scenario, string> = {
  hard_part: "Station next door vs. distant, stale reading",
  no_data: "No station in range",
  disagreeing_stations: "Nearby stations disagree",
  all_stale: "All readings are hours old",
  provider_down: "Data providers down",
};

export const API_URL: string = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/+$/, "") || "http://localhost:8000";

export class ApiError extends Error {
  constructor(message: string, readonly kind: "network" | "http" | "parse", readonly status?: number) {
    super(message);
  }
}

function isRecommendation(x: unknown): x is RecommendationResponse {
  return !!x && typeof x === "object" && "status" in x && "recommendation" in x && "grounds" in x;
}

/** Fetch from the API. A 503 still carries a full body (status "unavailable"), so it is data, not an error. */
export async function fetchRecommendation(scenario: Scenario | null, signal?: AbortSignal): Promise<Loaded> {
  const url = new URL(`${API_URL}/recommendation`);
  if (scenario) url.searchParams.set("scenario", scenario);
  let resp: Response;
  try {
    resp = await fetch(url, { signal, headers: { Accept: "application/json" } });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(`Can't reach the API at ${API_URL}.`, "network");
  }
  let body: unknown;
  try {
    body = await resp.json();
  } catch {
    throw new ApiError(`The API answered HTTP ${resp.status} without JSON.`, "parse", resp.status);
  }
  if (isRecommendation(body)) return { data: body, source: "api", clockOffsetMs: 0, receivedAt: Date.now() };
  const err = (body as { error?: { message?: string } })?.error;
  throw new ApiError(err?.message ?? `The API answered HTTP ${resp.status}.`, "http", resp.status);
}

/** History ranges the UI offers (the API accepts 1-168 hours; readings are kept 8 days). */
export const HISTORY_RANGES = [
  { hours: 24, label: "24 h" },
  { hours: 72, label: "3 days" },
  { hours: 168, label: "7 days" },
] as const;

function isHistory(x: unknown): x is StationHistory {
  return !!x && typeof x === "object" && "readings" in x && "gaps" in x && "since" in x && "until" in x;
}

/** One station's stored reports (GET /history). Only an API serving stored data keeps history. */
export async function fetchHistory(stationId: string, hours: number, signal?: AbortSignal): Promise<StationHistory> {
  const url = new URL(`${API_URL}/history`);
  url.searchParams.set("station", stationId);
  url.searchParams.set("hours", String(hours));
  let resp: Response;
  try {
    resp = await fetch(url, { signal, headers: { Accept: "application/json" } });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(`Can't reach the API at ${API_URL}.`, "network");
  }
  let body: unknown;
  try {
    body = await resp.json();
  } catch {
    throw new ApiError(`The API answered HTTP ${resp.status} without JSON.`, "parse", resp.status);
  }
  if (resp.ok && isHistory(body)) return body;
  // Errors are {"error": {"code", "message"}}: show the API's own message.
  const err = (body as { error?: { message?: string } })?.error;
  throw new ApiError(err?.message ?? `The API answered HTTP ${resp.status}.`, "http", resp.status);
}

const demoModules = import.meta.glob<{ default: RecommendationResponse }>("./demo/*.json");

/**
 * Offline demo: a recorded API response. Its ages are kept as they were when it was
 * recorded by reading it against a clock shifted back to `generated_at`.
 */
export async function loadDemo(scenario: Scenario): Promise<Loaded> {
  const load = demoModules[`./demo/${scenario}.json`];
  if (!load) throw new ApiError(`No demo snapshot for ${scenario}.`, "parse");
  const data = (await load()).default;
  const now = Date.now();
  return { data, source: "demo", clockOffsetMs: Date.parse(data.generated_at) - now, receivedAt: now };
}
