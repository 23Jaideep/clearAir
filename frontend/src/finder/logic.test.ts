import { describe, expect, it } from "vitest";
import { addDays, formatEstimate, formatWindow, indiaNow, nextRadius, sortGrounds, validateForm, type FormValues } from "./logic";
import { MOCK_SCENARIOS, mockResponse } from "./mock";
import type { FinderGround, FinderSearchRequest } from "./types";

// 2026-12-20 10:00 in India (04:30 UTC).
const NOW = Date.parse("2026-12-20T04:30:00Z");
const ok: FormValues = { location: "Sample place", date: "2026-12-20", start: "16:00", end: "18:00", radius: 10 };

describe("indiaNow / addDays", () => {
  it("uses India time, not UTC", () => {
    expect(indiaNow(Date.parse("2026-12-20T20:00:00Z"))).toEqual({ date: "2026-12-21", time: "01:30" });
  });
  it("adds days across month ends", () => {
    expect(addDays("2026-12-30", 3)).toBe("2027-01-02");
  });
});

describe("validateForm", () => {
  it("accepts a sensible search", () => {
    expect(validateForm(ok, NOW)).toEqual({});
  });
  it("needs a location", () => {
    expect(validateForm({ ...ok, location: "  " }, NOW).location).toBeTruthy();
  });
  it("rejects past dates and dates past the forecast horizon", () => {
    expect(validateForm({ ...ok, date: "2026-12-19" }, NOW).date).toMatch(/today or a later/);
    expect(validateForm({ ...ok, date: "2026-12-26" }, NOW).date).toMatch(/days ahead/);
    expect(validateForm({ ...ok, date: "2026-12-25" }, NOW).date).toBeUndefined();
  });
  it("needs the end after the start", () => {
    expect(validateForm({ ...ok, start: "18:00", end: "18:00" }, NOW).end).toMatch(/after the start/);
    expect(validateForm({ ...ok, start: "19:00", end: "08:00" }, NOW).end).toMatch(/after the start/);
  });
  it("rejects a window that already ended today, but not one on a later day", () => {
    expect(validateForm({ ...ok, start: "07:00", end: "09:00" }, NOW).end).toMatch(/already passed/);
    expect(validateForm({ ...ok, date: "2026-12-21", start: "07:00", end: "09:00" }, NOW)).toEqual({});
  });
  it("checks the radius", () => {
    expect(validateForm({ ...ok, radius: 0 }, NOW).radius).toBeTruthy();
    expect(validateForm({ ...ok, radius: 80 }, NOW).radius).toBeTruthy();
  });
});

describe("formatting", () => {
  it("never turns a missing estimate into 0", () => {
    expect(formatEstimate(null)).toBeNull();
    expect(formatEstimate(undefined)).toBeNull();
    expect(formatEstimate({ value: Number.NaN, low: 0, high: 0, unit: "µg/m³" })).toBeNull();
    expect(formatEstimate({ value: 78.4, low: 66, high: 92.2, unit: "µg/m³" })).toEqual({ value: "78", range: "66–92" });
  });
  it("labels the window relative to India's date", () => {
    expect(formatWindow("2026-12-20", "16:00", "18:00", NOW)).toBe("16:00–18:00 today");
    expect(formatWindow("2026-12-21", "07:00", "09:00", NOW)).toBe("07:00–09:00 tomorrow");
    expect(formatWindow("2026-12-23", "07:00", "09:00", NOW)).toBe("07:00–09:00 Wed 23 Dec");
  });
  it("offers the next radius up", () => {
    expect(nextRadius(10)).toBe(15);
    expect(nextRadius(25)).toBeNull();
  });
});

describe("sortGrounds", () => {
  const g = (id: string, rank: number | null, d: number) => ({ id, rank, distance_km: d }) as FinderGround;
  const list = [g("far-unranked", null, 9), g("second", 2, 1), g("near-unranked", null, 3), g("first", 1, 8)];
  it("keeps the backend's rank order and puts unranked grounds last, nearest first", () => {
    expect(sortGrounds(list, "rank").map((x) => x.id)).toEqual(["first", "second", "near-unranked", "far-unranked"]);
  });
  it("can sort purely by distance", () => {
    expect(sortGrounds(list, "distance").map((x) => x.id)).toEqual(["second", "near-unranked", "first", "far-unranked"]);
  });
  it("does not mutate its input", () => {
    sortGrounds(list, "distance");
    expect(list[0].id).toBe("far-unranked");
  });
});

describe("mock responses (contract sanity)", () => {
  const req: FinderSearchRequest = { location: { text: "Sample place" }, date: "2026-12-20", start: "16:00", end: "18:00", radius_km: 10 };
  const ok = MOCK_SCENARIOS.filter((s) => s !== "server_error" && s !== "network_error");

  it.each(ok)("%s is marked as mock and keeps missing values null", (s) => {
    const res = mockResponse(req, s, NOW);
    expect(res.mock).toBe(true);
    expect(res.contract_version).toBe("proposal-0");
    for (const gr of res.grounds) {
      expect(gr.name).toMatch(/^Sample /);
      if (gr.forecast.status === "unavailable") {
        expect(gr.forecast.pm25).toBeNull();
        expect(gr.forecast.pm10).toBeNull();
        expect(gr.forecast.aqi_category).toBeNull();
        expect(gr.rank).toBeNull();
      }
      for (const e of [gr.forecast.pm25, gr.forecast.pm10]) {
        if (e) expect(e.low <= e.value && e.value <= e.high).toBe(true);
      }
      expect(gr.distance_km).toBeLessThanOrEqual(req.radius_km);
    }
  });
  it("filters by radius", () => {
    expect(mockResponse({ ...req, radius_km: 5 }, "results", NOW).grounds.map((x) => x.id)).toEqual(["sample-a"]);
  });
  it("throws for the error scenarios", () => {
    expect(() => mockResponse(req, "server_error", NOW)).toThrow();
    expect(() => mockResponse(req, "network_error", NOW)).toThrow();
  });
  it("resolves a picked candidate even in the ambiguous scenario", () => {
    const res = mockResponse({ ...req, location: { lat: 28.7, lon: 77.1, label: "Picked" } }, "ambiguous_location", NOW);
    expect(res.status).toBe("ok");
    expect(res.query.resolved?.label).toBe("Picked");
  });
});
