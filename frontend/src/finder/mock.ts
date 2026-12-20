// MOCK DATA ONLY. Nothing here is a real ground, a real place lookup or a real air-quality value.
// Ground names say "Sample", coordinates are made-up offsets around a demo centre, and every
// response carries `mock: true` so the UI shows a "Sample data" banner.

import type { FinderGround, FinderSearchRequest, FinderSearchResponse, ResolvedLocation } from "./types";

export const MOCK_SCENARIOS = [
  "results",
  "partial_forecast",
  "no_forecast",
  "none_in_radius",
  "ambiguous_location",
  "location_not_found",
  "server_error",
  "network_error",
] as const;
export type MockScenario = (typeof MOCK_SCENARIOS)[number];

export const MOCK_SCENARIO_LABELS: Record<MockScenario, string> = {
  results: "Results",
  partial_forecast: "Some forecasts missing",
  no_forecast: "No forecasts at all",
  none_in_radius: "No grounds in radius",
  ambiguous_location: "Several matching places",
  location_not_found: "Place not found",
  server_error: "Server error",
  network_error: "Network error",
};

/** Demo centre for mock results (a made-up point; the label says so). */
const CENTRE: ResolvedLocation = { label: "Sample location (demo)", lat: 28.6139, lon: 77.209, admin_area: "Demo" };

const est = (value: number, low: number, high: number) => ({ value, low, high, unit: "µg/m³" as const });

function ground(
  n: string, dLat: number, dLon: number, distance_km: number, rank: number | null, extra: Partial<FinderGround>,
): FinderGround {
  return {
    id: `sample-${n.toLowerCase()}`,
    name: `Sample Ground ${n}`,
    sport_types: ["cricket"],
    location: { lat: CENTRE.lat + dLat, lon: CENTRE.lon + dLon },
    distance_km,
    address: "Demo address (not real)",
    source: { provider: "mock", attribution: "Sample data" },
    rank,
    recommendation_reason: null,
    forecast: {
      status: "ok", error_code: null, issued_at: null,
      pm25: null, pm10: null, aqi_category: null, summary: null,
    },
    reliability: { level: "unknown", reasons: [], nearest_station_km: null, data_age_minutes: null },
    ...extra,
  };
}

function baseGrounds(issuedAt: string): FinderGround[] {
  return [
    ground("A", 0.021, -0.012, 2.6, 1, {
      sport_types: ["cricket"],
      recommendation_reason: "Sample reason: lowest predicted PM2.5 range in this window, with a station close by.",
      forecast: { status: "ok", issued_at: issuedAt, pm25: est(78, 66, 92), pm10: est(141, 120, 165),
                  aqi_category: "Satisfactory", summary: "Sample: improving through the afternoon." },
      reliability: { level: "high", reasons: ["Sample: station 0.8 km away, reported 20 min ago"],
                     nearest_station_km: 0.8, data_age_minutes: 20 },
    }),
    ground("B", -0.034, 0.041, 5.7, 2, {
      sport_types: ["cricket", "football"],
      recommendation_reason: "Sample reason: similar forecast to the top ground, but its range is wider.",
      forecast: { status: "ok", issued_at: issuedAt, pm25: est(96, 62, 138), pm10: est(170, 118, 231),
                  aqi_category: "Moderate", summary: "Sample: steady, haze likely." },
      reliability: { level: "low", reasons: ["Sample: nearest station 7.8 km away", "Sample: last report 9 h ago"],
                     nearest_station_km: 7.8, data_age_minutes: 540 },
    }),
    ground("C", 0.052, 0.058, 8.1, 3, {
      sport_types: ["cricket"],
      recommendation_reason: "Sample reason: highest predicted PM2.5 of the ranked grounds.",
      forecast: { status: "ok", issued_at: issuedAt, pm25: est(212, 188, 240), pm10: est(318, 280, 360),
                  aqi_category: "Very Poor", summary: "Sample: worsening towards evening." },
      reliability: { level: "medium", reasons: ["Sample: two stations within 3 km disagree"],
                     nearest_station_km: 2.4, data_age_minutes: 75 },
    }),
  ];
}

function withoutForecast(g: FinderGround, code: string): FinderGround {
  return {
    ...g, rank: null, recommendation_reason: null,
    forecast: { status: "unavailable", error_code: code, issued_at: null, pm25: null, pm10: null, aqi_category: null, summary: null },
    reliability: { level: "unknown", reasons: ["Sample: no forecast for this location"], nearest_station_km: null, data_age_minutes: null },
  };
}

export class MockNetworkError extends Error {
  constructor() { super("Mock network error"); this.name = "MockNetworkError"; }
}
export class MockHttpError extends Error {
  status: number;
  constructor(status: number, message: string) { super(message); this.name = "MockHttpError"; this.status = status; }
}

/** Build the mock response for a request + scenario. Deterministic for a given `nowMs`. */
export function mockResponse(req: FinderSearchRequest, scenario: MockScenario, nowMs: number): FinderSearchResponse {
  if (scenario === "network_error") throw new MockNetworkError();
  if (scenario === "server_error") throw new MockHttpError(502, "The ground search service returned an error (mock).");

  const text = "text" in req.location ? req.location.text : null;
  const picked = "lat" in req.location ? { label: req.location.label, lat: req.location.lat, lon: req.location.lon } : null;
  const issuedAt = new Date(nowMs - 3 * 3_600_000).toISOString();
  const base: FinderSearchResponse = {
    contract_version: "proposal-0",
    mock: true,
    status: "ok",
    query: { text, resolved: picked ?? CENTRE, date: req.date, start: req.start, end: req.end,
             radius_km: req.radius_km, timezone: "Asia/Kolkata" },
    generated_at: new Date(nowMs).toISOString(),
    aqi_standard: "naqi",
    grounds: [],
    notices: [],
    attribution: ["Sample data for UI development; not real grounds or measurements."],
  };

  // A picked candidate always resolves, whatever the scenario was.
  if (!picked && scenario === "ambiguous_location") {
    return { ...base, status: "ambiguous_location", query: { ...base.query, resolved: null },
      candidates: [
        { label: `${text} (sample match 1)`, lat: 28.61, lon: 77.21, admin_area: "Demo district 1" },
        { label: `${text} (sample match 2)`, lat: 28.7, lon: 77.1, admin_area: "Demo district 2" },
        { label: `${text} (sample match 3)`, lat: 28.5, lon: 77.3, admin_area: "Demo district 3" },
      ] };
  }
  if (!picked && scenario === "location_not_found") {
    return { ...base, status: "location_not_found", query: { ...base.query, resolved: null } };
  }

  const all = baseGrounds(issuedAt).filter((g) => g.distance_km <= req.radius_km);
  switch (scenario) {
    case "none_in_radius":
      return { ...base, grounds: [] };
    case "partial_forecast": {
      const [a, b, c] = baseGrounds(issuedAt);
      const d = withoutForecast(ground("D", -0.01, -0.05, 4.9, null, {}), "unavailable");
      return { ...base, grounds: [a, { ...c, rank: 2 }, withoutForecast(b, "no_series"), d].filter((g) => g.distance_km <= req.radius_km),
               notices: ["Sample notice: forecasts were unavailable for some grounds."] };
    }
    case "no_forecast":
      return { ...base, grounds: all.map((g) => withoutForecast(g, "unavailable")),
               notices: ["Sample notice: the forecast service could not be reached."] };
    default:
      return { ...base, grounds: all };
  }
}
