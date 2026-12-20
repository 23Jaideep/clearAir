// Pure formatting and mapping helpers (unit-tested in format.test.ts).

export type Tone = "good" | "warning" | "serious" | "critical" | "unknown";

/** AQI categories mean good/bad, so they wear the reserved status scale (always with icon + label). */
const CATEGORY_TONE: Record<string, Tone> = {
  // India NAQI
  Good: "good",
  Satisfactory: "good",
  Moderate: "warning",
  Poor: "serious",
  "Very Poor": "critical",
  Severe: "critical",
  // US EPA
  "Unhealthy for Sensitive Groups": "serious",
  Unhealthy: "critical",
  "Very Unhealthy": "critical",
  Hazardous: "critical",
};

export function categoryTone(category: string | null | undefined, standard: "naqi" | "us_epa" = "naqi"): Tone {
  if (!category) return "unknown";
  if (standard === "us_epa" && category === "Moderate") return "warning";
  return CATEGORY_TONE[category] ?? "unknown";
}

/** Upper AQI of the "Recommended" and "Caution" verdict bands (mirrors backend VERDICTS). */
export function verdictLimits(standard: "naqi" | "us_epa"): { recommended: number; caution: number } {
  return standard === "us_epa" ? { recommended: 100, caution: 150 } : { recommended: 100, caution: 200 };
}

/** Freshness labels, same thresholds as backend confidence.Thresholds (2 / 6 / 12 h). */
export function freshnessLabel(ageH: number | null): "fresh" | "delayed" | "stale" | "expired" | "missing" {
  if (ageH === null || Number.isNaN(ageH)) return "missing";
  const a = Math.max(0, ageH);
  if (a <= 2) return "fresh";
  if (a <= 6) return "delayed";
  if (a <= 12) return "stale";
  return "expired";
}

export function ageHours(iso: string | null | undefined, nowMs: number): number | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : (nowMs - t) / 3_600_000;
}

/** "just now", "18 min ago", "2 h 5 min ago", "9 h ago", "3 days ago". */
export function formatAgo(iso: string | null | undefined, nowMs: number): string {
  const h = ageHours(iso, nowMs);
  if (h === null) return "time unknown";
  if (h < 0) return "just now"; // small clock skew
  const min = Math.round(h * 60);
  if (min < 1) return "just now";
  if (min < 60) return `${min} min ago`;
  if (h < 10) {
    const whole = Math.floor(h);
    const rest = Math.round((h - whole) * 60);
    return rest === 0 || rest === 60 ? `${rest === 60 ? whole + 1 : whole} h ago` : `${whole} h ${rest} min ago`;
  }
  if (h < 48) return `${Math.round(h)} h ago`;
  return `${Math.round(h / 24)} days ago`;
}

export function formatKm(km: number): string {
  return km < 1 ? `${Math.round(km * 1000)} m` : `${km.toFixed(1)} km`;
}

/** Local clock time in the response's timezone, e.g. "13:30". */
export function formatTime(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone }).format(new Date(iso));
}

export function dayKey(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat("en-CA", { year: "numeric", month: "2-digit", day: "2-digit", timeZone }).format(new Date(iso));
}

/** "Today", "Tomorrow" or "Sat 20 Dec", relative to nowMs in the response's timezone. */
export function dayLabel(iso: string, nowMs: number, timeZone: string): string {
  const d = dayKey(iso, timeZone);
  const today = dayKey(new Date(nowMs).toISOString(), timeZone);
  const tomorrow = dayKey(new Date(nowMs + 86_400_000).toISOString(), timeZone);
  if (d === today) return "Today";
  if (d === tomorrow) return "Tomorrow";
  return new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone }).format(new Date(iso));
}

export function pct(value: number, max: number): number {
  return Math.max(0, Math.min(100, (value / max) * 100));
}

/** Short provider-error explanation for people, keyed by the API's error codes. */
export const PROVIDER_ERRORS: Record<string, string> = {
  unavailable: "the data provider could not be reached",
  auth: "the data provider rejected our API key",
  rate_limited: "the data provider asked us to slow down",
  http_error: "the data provider returned an error",
  bad_response: "the data provider sent something unexpected",
  missing_api_key: "no API key is configured for station data",
  not_collected: "no data has been collected yet",
  store_unavailable: "stored data could not be read",
  bad_snapshot: "stored data could not be read",
  no_series: "the forecast came back empty",
};

export const REJECTION_REASONS: Record<string, string> = {
  unsupported_pollutant: "not PM2.5 or PM10",
  bad_coordinates: "station location missing or invalid",
  missing_timestamp: "no measurement time",
  naive_timestamp: "measurement time has no timezone",
  future_timestamp: "measurement time is in the future",
  missing_value: "no value",
  not_a_number: "value is not a number",
  non_positive_value: "value is zero or negative",
  implausible_value: "value is implausibly high",
  bad_unit: "unit is not µg/m³",
  duplicate: "reported twice",
  superseded: "a newer value exists",
  out_of_sync: "much older than the station's other value",
};
