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

export type Source = "api" | "demo";

export interface Loaded {
  data: RecommendationResponse;
  source: Source;
  /** Add to Date.now() to get the clock the data should be read against (demo snapshots). */
  clockOffsetMs: number;
  receivedAt: number;
}
