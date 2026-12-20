import { describe, expect, it } from "vitest";
import { ageHours, categoryTone, dayLabel, formatAgo, formatKm, formatTime, freshnessLabel, pct, verdictLimits } from "./format";

const NOW = Date.parse("2026-12-19T02:30:00Z"); // 08:00 IST
const ago = (h: number) => new Date(NOW - h * 3_600_000).toISOString();

describe("categoryTone", () => {
  it("maps NAQI categories onto the status scale", () => {
    expect(categoryTone("Good")).toBe("good");
    expect(categoryTone("Satisfactory")).toBe("good");
    expect(categoryTone("Moderate")).toBe("warning");
    expect(categoryTone("Poor")).toBe("serious");
    expect(categoryTone("Very Poor")).toBe("critical");
    expect(categoryTone("Severe")).toBe("critical");
  });
  it("maps US EPA categories", () => {
    expect(categoryTone("Moderate", "us_epa")).toBe("warning");
    expect(categoryTone("Unhealthy for Sensitive Groups", "us_epa")).toBe("serious");
    expect(categoryTone("Hazardous", "us_epa")).toBe("critical");
  });
  it("is unknown for missing or unrecognised categories", () => {
    expect(categoryTone(null)).toBe("unknown");
    expect(categoryTone("Sparkly")).toBe("unknown");
  });
});

describe("freshness", () => {
  it("uses the backend thresholds of 2, 6 and 12 hours", () => {
    expect(freshnessLabel(0.3)).toBe("fresh");
    expect(freshnessLabel(2)).toBe("fresh");
    expect(freshnessLabel(2.01)).toBe("delayed");
    expect(freshnessLabel(6.5)).toBe("stale");
    expect(freshnessLabel(12.5)).toBe("expired");
    expect(freshnessLabel(null)).toBe("missing");
  });
  it("treats slight clock skew as fresh", () => {
    expect(freshnessLabel(-0.05)).toBe("fresh");
  });
  it("ages a reading against the given clock", () => {
    expect(ageHours(ago(9), NOW)).toBeCloseTo(9);
    expect(ageHours(null, NOW)).toBeNull();
    expect(ageHours("not a date", NOW)).toBeNull();
    // the same reading becomes stale as time passes
    expect(freshnessLabel(ageHours(ago(1.5), NOW))).toBe("fresh");
    expect(freshnessLabel(ageHours(ago(1.5), NOW + 1 * 3_600_000))).toBe("delayed");
  });
});

describe("formatAgo", () => {
  it("formats in readable steps", () => {
    expect(formatAgo(ago(0), NOW)).toBe("just now");
    expect(formatAgo(ago(18 / 60), NOW)).toBe("18 min ago");
    expect(formatAgo(ago(2 + 5 / 60), NOW)).toBe("2 h 5 min ago");
    expect(formatAgo(ago(3), NOW)).toBe("3 h ago");
    expect(formatAgo(ago(14.4), NOW)).toBe("14 h ago");
    expect(formatAgo(ago(72), NOW)).toBe("3 days ago");
    expect(formatAgo(null, NOW)).toBe("time unknown");
    expect(formatAgo(new Date(NOW + 60_000).toISOString(), NOW)).toBe("just now");
  });
  it("rounds 59.9 minutes past the hour up to the next hour", () => {
    expect(formatAgo(ago(2 + 59.8 / 60), NOW)).toBe("3 h ago");
  });
});

describe("times and sizes", () => {
  it("shows clock time in the response's timezone", () => {
    expect(formatTime("2026-12-19T08:00:00Z", "Asia/Kolkata")).toBe("13:30");
  });
  it("labels days relative to now in that timezone", () => {
    expect(dayLabel("2026-12-19T08:00:00Z", NOW, "Asia/Kolkata")).toBe("Today");
    expect(dayLabel("2026-12-20T08:00:00Z", NOW, "Asia/Kolkata")).toBe("Tomorrow");
    expect(dayLabel("2026-12-22T08:00:00Z", NOW, "Asia/Kolkata")).toMatch(/22 Dec/);
  });
  it("formats distances", () => {
    expect(formatKm(0.31)).toBe("310 m");
    expect(formatKm(2.333)).toBe("2.3 km");
  });
  it("clamps percentages", () => {
    expect(pct(250, 500)).toBe(50);
    expect(pct(900, 500)).toBe(100);
    expect(pct(-5, 500)).toBe(0);
  });
  it("mirrors the backend verdict limits", () => {
    expect(verdictLimits("naqi")).toEqual({ recommended: 100, caution: 200 });
    expect(verdictLimits("us_epa")).toEqual({ recommended: 100, caution: 150 });
  });
});
