// Pure helpers for the Ground Finder (unit-tested in logic.test.ts).

import type { Estimate, FinderGround } from "./types";

export const TIMEZONE = "Asia/Kolkata";
export const RADIUS_OPTIONS = [5, 10, 15, 25] as const;
export const DEFAULT_RADIUS_KM = 10;
/** How far ahead the form allows. A UI placeholder: the real horizon depends on the forecast provider. */
export const MAX_DAYS_AHEAD = 5;

export interface FormValues {
  location: string;
  date: string;   // YYYY-MM-DD
  start: string;  // HH:MM
  end: string;    // HH:MM
  radius: number;
}
export type FormErrors = Partial<Record<keyof FormValues, string>>;

/** Today's date and the current HH:MM in India. */
export function indiaNow(nowMs: number): { date: string; time: string } {
  const d = new Date(nowMs);
  const date = new Intl.DateTimeFormat("en-CA", { timeZone: TIMEZONE, year: "numeric", month: "2-digit", day: "2-digit" }).format(d);
  const time = new Intl.DateTimeFormat("en-GB", { timeZone: TIMEZONE, hour: "2-digit", minute: "2-digit", hour12: false }).format(d);
  return { date, time };
}

export function addDays(date: string, days: number): string {
  const [y, m, d] = date.split("-").map(Number);
  const t = new Date(Date.UTC(y, m - 1, d + days));
  return t.toISOString().slice(0, 10);
}

const minutes = (hhmm: string) => {
  const [h, m] = hhmm.split(":").map(Number);
  return h * 60 + m;
};

export function defaultForm(nowMs: number): FormValues {
  return { location: "", date: indiaNow(nowMs).date, start: "16:00", end: "18:00", radius: DEFAULT_RADIUS_KM };
}

export function validateForm(v: FormValues, nowMs: number): FormErrors {
  const errors: FormErrors = {};
  const today = indiaNow(nowMs);
  if (v.location.trim().length < 2) errors.location = "Enter a place, area or address in India.";

  if (!/^\d{4}-\d{2}-\d{2}$/.test(v.date)) errors.date = "Choose a date.";
  else if (v.date < today.date) errors.date = "Choose today or a later date.";
  else if (v.date > addDays(today.date, MAX_DAYS_AHEAD)) errors.date = `Forecasts only reach ${MAX_DAYS_AHEAD} days ahead.`;

  const timeOk = (t: string) => /^\d{2}:\d{2}$/.test(t);
  if (!timeOk(v.start)) errors.start = "Choose a start time.";
  if (!timeOk(v.end)) errors.end = "Choose an end time.";
  if (!errors.start && !errors.end) {
    if (minutes(v.end) <= minutes(v.start)) errors.end = "End time must be after the start time.";
    else if (!errors.date && v.date === today.date && minutes(v.end) <= minutes(today.time)) {
      errors.end = "That time has already passed today.";
    }
  }

  if (!Number.isFinite(v.radius) || v.radius < 1 || v.radius > 50) errors.radius = "Choose a radius between 1 and 50 km.";
  return errors;
}

/** Next larger radius option, for the "widen search" action; null when already at the largest. */
export function nextRadius(current: number): number | null {
  return RADIUS_OPTIONS.find((r) => r > current) ?? null;
}

/** "78 µg/m³ (66–92)" or null when there is no estimate. Never formats a missing value as 0. */
export function formatEstimate(e: Estimate | null | undefined): { value: string; range: string } | null {
  if (!e || !Number.isFinite(e.value)) return null;
  return { value: `${Math.round(e.value)}`, range: `${Math.round(e.low)}–${Math.round(e.high)}` };
}

export type SortKey = "rank" | "distance";

/** Ranked grounds first in backend order, then unranked by distance. Or everything by distance. */
export function sortGrounds(grounds: FinderGround[], key: SortKey): FinderGround[] {
  const copy = [...grounds];
  if (key === "distance") return copy.sort((a, b) => a.distance_km - b.distance_km);
  return copy.sort((a, b) => {
    if (a.rank !== null && b.rank !== null) return a.rank - b.rank;
    if (a.rank !== null) return -1;
    if (b.rank !== null) return 1;
    return a.distance_km - b.distance_km;
  });
}

export function hasForecast(g: FinderGround): boolean {
  return g.forecast.status !== "unavailable" && (g.forecast.pm25 !== null || g.forecast.pm10 !== null);
}

export function formatWindow(date: string, start: string, end: string, nowMs: number): string {
  const today = indiaNow(nowMs).date;
  const day = date === today ? "today" : date === addDays(today, 1) ? "tomorrow"
    : new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" })
        .format(new Date(`${date}T00:00:00Z`));
  return `${start}–${end} ${day}`;
}
