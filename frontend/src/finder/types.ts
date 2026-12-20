// Smart Ground Finder: frontend data contract.
//
// PROPOSAL ONLY (contract_version "proposal-0"). The backend owner decides the real API; this file is
// what the UI is built against so the two can be compared. Rules the UI relies on:
//   * A missing reading is `null`, never 0. The UI never shows null as a number or as a "Good" category.
//   * `rank` comes from the backend. The UI does not compute a ranking; `null` means "not ranked".
//   * Everything in a response with `mock: true` is demonstration data, not real grounds or air quality.

export type AqiStandard = "naqi" | "us_epa";

export interface ResolvedLocation {
  label: string;           // "Connaught Place, New Delhi"
  lat: number;
  lon: number;
  admin_area?: string | null; // state / district, to tell same-named places apart
}

/** What the search form sends. Either free text or a location already picked from candidates. */
export interface FinderSearchRequest {
  location: { text: string } | { lat: number; lon: number; label: string };
  date: string;       // YYYY-MM-DD, in `timezone` (Asia/Kolkata)
  start: string;      // HH:MM
  end: string;        // HH:MM, after start
  radius_km: number;  // default 10
}

/** A predicted concentration with its uncertainty range. */
export interface Estimate {
  value: number;
  low: number;
  high: number;
  unit: "µg/m³";
}

export interface GroundForecast {
  status: "ok" | "partial" | "unavailable";
  error_code?: string | null;     // why it is partial/unavailable; see PROVIDER_ERRORS
  issued_at: string | null;       // when the forecast model run was issued (ISO 8601)
  pm25: Estimate | null;          // over the requested window
  pm10: Estimate | null;
  aqi_category: string | null;    // category name in `aqi_standard`, or null when unknown
  summary: string | null;         // short human text, written by the backend
}

export interface Reliability {
  level: "high" | "medium" | "low" | "unknown";
  reasons: string[];              // backend-written, e.g. "Nearest station 7.8 km away"
  nearest_station_km: number | null;
  data_age_minutes: number | null;
}

export interface FinderGround {
  id: string;
  name: string;
  sport_types: string[];          // "cricket", "football", …
  location: { lat: number; lon: number };
  distance_km: number;            // from the resolved search location
  address?: string | null;
  source: { provider: string; attribution?: string | null };
  rank: number | null;            // 1 = best; null = not ranked (e.g. no forecast)
  recommendation_reason: string | null;
  forecast: GroundForecast;
  reliability: Reliability;
}

export interface FinderSearchResponse {
  contract_version: "proposal-0";
  mock?: boolean;
  status: "ok" | "ambiguous_location" | "location_not_found";
  query: {
    text: string | null;
    resolved: ResolvedLocation | null;
    date: string;
    start: string;
    end: string;
    radius_km: number;
    timezone: string;             // "Asia/Kolkata"
  };
  candidates?: ResolvedLocation[]; // present when status is "ambiguous_location"
  generated_at: string;
  aqi_standard: AqiStandard;
  grounds: FinderGround[];
  notices: string[];
  attribution: string[];          // credits for map/place/forecast data sources
}

/** Error body for non-2xx responses (proposal). */
export interface FinderErrorBody {
  error: { code: string; message: string };
}
