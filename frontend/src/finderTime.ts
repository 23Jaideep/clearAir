/**
 * Ground finder time rules, the same as the API's (finder/service.py):
 * today only, in IST (UTC+5:30, no daylight saving), whole-hour starts not in the past,
 * windows of 1-3 hours that end by midnight.
 */
export const IST_OFFSET_MS = 330 * 60_000;

/** Today's date in IST, YYYY-MM-DD. */
export function istToday(nowMs: number): string {
  return new Date(nowMs + IST_OFFSET_MS).toISOString().slice(0, 10);
}

/** UTC ms of hour `h` (0-24) today in IST. */
export function istHourMs(nowMs: number, h: number): number {
  const d = new Date(nowMs + IST_OFFSET_MS);
  return Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), h) - IST_OFFSET_MS;
}

/** Start hours still possible today for a window of `hours`. */
export function startOptions(nowMs: number, hours: number): number[] {
  const out: number[] = [];
  for (let h = 0; h + hours <= 24; h++) if (istHourMs(nowMs, h) >= nowMs) out.push(h);
  return out;
}

export function hourLabel(h: number): string {
  return `${String(h % 24).padStart(2, "0")}:00`;
}

/** e.g. "Sun 20 Dec". */
export function istDayLabel(nowMs: number): string {
  return new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "Asia/Kolkata" })
    .format(new Date(nowMs));
}
