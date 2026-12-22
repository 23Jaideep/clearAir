import type { FinderResponse, Loaded, NearbyResponse, PlacesResponse, RecommendationResponse, StationHistory } from "./types";

export const SCENARIOS = ["hard_part", "no_data", "disagreeing_stations", "all_stale", "provider_down"] as const;
export type Scenario = (typeof SCENARIOS)[number];

export const SCENARIO_LABELS: Record<Scenario, string> = {
  hard_part: "Station next door vs. distant, stale reading",
  no_data: "No station in range",
  disagreeing_stations: "Nearby stations disagree",
  all_stale: "All readings are hours old",
  provider_down: "Data providers down",
};

/** Remove trailing "/" characters without a backtracking regular expression. */
function stripTrailingSlashes(value: string): string {
  let end = value.length;
  while (end > 0 && value[end - 1] === "/") end--;
  return value.slice(0, end);
}

const rawApiUrl = import.meta.env.VITE_API_URL as string | undefined;
export const API_URL: string = (rawApiUrl === undefined ? undefined : stripTrailingSlashes(rawApiUrl)) || "http://localhost:8000";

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

async function getJson(url: URL, signal?: AbortSignal): Promise<{ resp: Response; body: unknown }> {
  let resp: Response;
  try {
    resp = await fetch(url, { signal, headers: { Accept: "application/json" } });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(`Can't reach the API at ${API_URL}.`, "network");
  }
  try {
    return { resp, body: await resp.json() };
  } catch {
    throw new ApiError(`The API answered HTTP ${resp.status} without JSON.`, "parse", resp.status);
  }
}

function apiMessage(body: unknown, status: number): string {
  return (body as { error?: { message?: string } })?.error?.message ?? `The API answered HTTP ${status}.`;
}

/** Finder limits; the API enforces the same ones. */
export const FINDER_RADII = [5, 10, 15, 20, 25] as const;
export const FINDER_DEFAULT_RADIUS = 10;
export const FINDER_HOURS = [1, 2, 3] as const;

export interface FinderQuery {
  lat: number;
  lon: number;
  radiusKm: number;
  /** Start hour today, IST. */
  start: number;
  hours: number;
  /** Today's IST date, YYYY-MM-DD. */
  date: string;
}

function isFinder(x: unknown): x is FinderResponse {
  return !!x && typeof x === "object" && "outcome" in x && "results" in x && "counts" in x;
}

/**
 * Ground finder (GET /finder). A 503 still carries a full body with `outcome` and a message,
 * so it is returned as data; only malformed requests (400) and unreachable APIs throw.
 */
export async function fetchFinder(q: FinderQuery, signal?: AbortSignal): Promise<FinderResponse> {
  const url = new URL(`${API_URL}/finder`);
  url.searchParams.set("lat", q.lat.toFixed(5));
  url.searchParams.set("lon", q.lon.toFixed(5));
  url.searchParams.set("radius_km", String(q.radiusKm));
  url.searchParams.set("start", String(q.start));
  url.searchParams.set("hours", String(q.hours));
  url.searchParams.set("date", q.date);
  const { resp, body } = await getJson(url, signal);
  if (isFinder(body)) return body;
  throw new ApiError(apiMessage(body, resp.status), "http", resp.status);
}

/** Place search for the finder (GET /places). */
export async function fetchPlaces(text: string, signal?: AbortSignal): Promise<PlacesResponse> {
  const url = new URL(`${API_URL}/places`);
  url.searchParams.set("q", text);
  const { resp, body } = await getJson(url, signal);
  if (resp.ok && body && typeof body === "object" && "places" in body) return body as PlacesResponse;
  throw new ApiError(apiMessage(body, resp.status), "http", resp.status);
}

export const NEARBY_RADII = [5, 10, 15, 25] as const;
export const NEARBY_DEFAULT_RADIUS = 10;

function isNearby(x: unknown): x is NearbyResponse {
  return !!x && typeof x === "object" && "outcome" in x && "search" in x && "comparison" in x;
}

/**
 * Compare the grounds near a place (GET /nearby). Live provider calls per request, so it can take
 * several seconds. A 503 still carries a full body with `outcome`, so it is returned as data.
 */
export async function fetchNearby(lat: number, lon: number, radiusKm: number, signal?: AbortSignal): Promise<NearbyResponse> {
  const url = new URL(`${API_URL}/nearby`);
  url.searchParams.set("lat", lat.toFixed(5));
  url.searchParams.set("lon", lon.toFixed(5));
  url.searchParams.set("radius_km", String(radiusKm));
  const { resp, body } = await getJson(url, signal);
  if (isNearby(body)) return body;
  throw new ApiError(apiMessage(body, resp.status), "http", resp.status);
}

/** Wrap a /nearby comparison so the dashboard components can show it like /recommendation. */
export function nearbyLoaded(r: NearbyResponse): Loaded | null {
  if (!r.comparison) return null;
  const now = Date.now();
  return { data: { ...r.comparison, data_mode: "live" } as RecommendationResponse, source: "api", clockOffsetMs: 0, receivedAt: now };
}
