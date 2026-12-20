// Response types for GET /recommendation. Mirrors docs/api.md.

export type Status = "ok" | "insufficient_data" | "unavailable";
export type Decision = "clear" | "safer_choice" | "close_call" | "only_option" | "insufficient_data";
export type ConfidenceLabel = "High" | "Medium" | "Low" | "None";
export type Verdict = "Recommended" | "Caution" | "Avoid" | "Unknown";

export interface ProviderStatus {
  source: string;
  ok: boolean;
  error_code: string | null;
  message: string;
  warnings: string[];
}

export interface Assessment {
  ground_id: string;
  ground_name: string;
  has_data: boolean;
  aqi: number | null;
  category: string | null;
  dominant: string | null;
  aqi_low: number | null;
  aqi_high: number | null;
  category_high: string | null;
  confidence: number;
  confidence_label: ConfidenceLabel;
  uncertainty: number | null;
  evidence: string;
}

export interface Window {
  start: string;
  end: string;
  label?: string;
  aqi: number | null;
  category: string | null;
  dominant: string | null;
  verdict: Verdict;
  confidence: number;
  confidence_label: ConfidenceLabel;
  lead_h: number;
  calibration: number;
}

export interface TimeChoice extends Window {
  ground_id: string;
  label: string;
  verified_by_measurements: boolean;
  advice: string;
}

export interface Station {
  station_id: string;
  station_name: string;
  distance_km: number;
  reported_at: string | null;
  age_h: number | null;
  pm25: number | null;
  pm10: number | null;
  freshness: number;
  freshness_label: string;
  proximity: number;
  proximity_label: string;
  completeness: number;
  weight: number;
  used: boolean;
  excluded_reason: string | null;
  provider: string | null;
  is_monitor: boolean | null;
}

export interface SilentStation {
  station_id: string;
  station_name: string;
  provider: string | null;
  distance_km: number;
  last_reported_at: string;
  age_h: number;
}

export interface Rejection {
  subject: string;
  pollutant: string | null;
  reason: string;
  detail: string;
}

export interface HourlyPoint {
  time: string;
  pm25: number | null;
  pm10: number | null;
  aqi: number | null;
  category: string | null;
  in_practice_hours: boolean;
  calibration: number;
}

export interface Ground {
  id: string;
  name: string;
  lat: number;
  lon: number;
  ground_type: "real" | "sample";
  note: string | null;
  measured: {
    kind: "measured";
    status: ProviderStatus;
    pm25: number | null;
    pm10: number | null;
    confidence: number;
    confidence_label: ConfidenceLabel;
    evidence: number;
    agreement: number;
    stations_used: number;
  };
  stations: Station[];
  silent_stations: SilentStation[];
  silent_stations_hidden: number;
  rejections: Rejection[];
  forecast: {
    kind: "modelled";
    status: ProviderStatus;
    note: string;
    model: string | null;
    hours: number;
    fetched_at?: string;
    hourly?: HourlyPoint[];
  };
  windows: Window[];
}

export interface RecommendationResponse {
  data_mode: "fixture" | "live" | "stored";
  scenario?: string;
  /** Stored mode only: the newest ingest run (data is collected on a schedule, then scored per request). */
  last_ingest?: { at: string | null; ok: boolean | null; providers_ok: boolean | null } | null;
  generated_at: string;
  status: Status;
  data_sources: string[];
  timezone: string;
  aqi_standard: "naqi" | "us_epa";
  recommendation: {
    headline: string;
    ground: {
      decision: Decision;
      decision_meaning: string;
      ground_id: string | null;
      ranking: string[];
      headline: string;
      reasons: string[];
      assessments: Assessment[];
    };
    time: TimeChoice | null;
  };
  grounds: Ground[];
  notes: string[];
  error?: { code: string; message: string };
}

// GET /history (stored mode only): one station's stored reports and reporting gaps. Mirrors docs/api.md.

export interface HistoryReading {
  reported_at: string;
  pm25: number | null;
  pm10: number | null;
}

export interface HistoryGap {
  from: string;
  /** null: the station is silent now. */
  to: string | null;
  hours: number;
}

export interface StationHistory {
  station_id: string;
  /** null when nothing is stored for this station in the window. */
  station_name: string | null;
  since: string;
  until: string;
  last_reported_at: string | null;
  readings: HistoryReading[];
  gaps: HistoryGap[];
  note: string;
}

export type Source = "api";

export interface Loaded {
  data: RecommendationResponse;
  source: Source;
  /** Add to Date.now() to get the clock the data should be read against (0 for live data). */
  clockOffsetMs: number;
  receivedAt: number;
}

// GET /finder and GET /places: the Smart Ground Finder. Mirrors docs/api.md.

export type FinderOutcome = "ok" | "no_grounds" | "insufficient_data" | "grounds_unavailable" | "forecast_unavailable";

export interface FinderHour {
  /** Start of the forecast hour (IST, half past the hour). */
  time: string;
  pm25: number;
  pm10: number;
  aqi: number;
}

export interface FinderGround {
  rank: number;
  name: string;
  /** false: the name is our "Unnamed cricket ground, <area>" label. */
  named: boolean;
  distance_km: number;
  lat: number;
  lon: number;
  kind: "pitch" | "stadium" | "sports_centre" | "nets";
  area: string | null;
  access: string | null;
  osm_url: string | null;
  aqi: number;
  aqi_low: number;
  aqi_high: number;
  category: string;
  dominant: "pm25" | "pm10";
  verdict: Verdict;
  confidence: number;
  confidence_label: ConfidenceLabel;
  forecast_cell: string;
  /** How many other rated grounds share this exact forecast. */
  tied_with: number;
  hourly: FinderHour[];
}

export interface FinderResponse {
  data_mode: "fixture" | "live" | "stored";
  outcome: FinderOutcome;
  message: string;
  window: { date: string; start: string; end: string; hours: number; lead_h: number; timezone: string };
  search: {
    lat: number; lon: number; radius_km: number; searched_km?: number; complete?: boolean;
    places_scanned?: number; cached?: boolean; warnings?: string[]; error_code?: string | null;
  };
  counts: { found: number; rated: number; not_rated: number; shown: number };
  results: FinderGround[];
  notes: string[];
  forecast: { kind: "modelled"; source: string; model: string; fetched_at: string | null; covers_until: string | null };
  labels: { data: string; confidence: string; tie: string };
  aqi_standard: "naqi" | "us_epa";
  aqi_method_note: string;
  attribution: string[];
  fixture_note?: string;
  error?: { code: string; message: string };
}

export interface PlaceMatch {
  name: string;
  /** Full address: two places can share a name. */
  label: string;
  lat: number;
  lon: number;
  kind: string | null;
  city: string | null;
  state: string | null;
}

export interface PlacesResponse {
  data_mode: "fixture" | "live" | "stored";
  query: string;
  places: PlaceMatch[];
  cached: boolean;
  attribution: string;
  fixture_note?: string;
}
// GET /nearby: the full evidence-aware comparison for the cricket grounds near any place in India.
export interface NearbyResponse {
  data_mode: "live";
  outcome: "ok" | "no_grounds" | "grounds_unavailable" | "unavailable";
  message: string;
  query: { lat: number; lon: number; radius_km: number };
  search: {
    radius_km: number;
    searched_km: number;
    complete: boolean;
    grounds_found: number;
    grounds_compared?: number;
    error_code: string | null;
    attribution: string;
    note: string;
  };
  /** Same shape as /recommendation (without data_mode); null when there was nothing to compare. */
  comparison: Omit<RecommendationResponse, "data_mode"> | null;
  error?: { code: string; message: string };
}
