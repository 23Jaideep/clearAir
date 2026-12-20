import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { HistoryGap, HistoryReading, StationHistory as History } from "../types";
import { StationHistory } from "./StationHistory";

// Test inputs shaped like real GET /history responses (see docs/api.md); values are made up.
const UNTIL = "2026-12-19T02:30:00+00:00"; // 08:00 IST
const NOW = Date.parse(UNTIL);
const hoursBefore = (h: number) => new Date(NOW - h * 3_600_000).toISOString().replace(".000Z", "+00:00");

function history(hours: number, readings: HistoryReading[], gaps: (since: string) => HistoryGap[]): History {
  const since = hoursBefore(hours);
  return {
    station_id: "fx-1", station_name: readings.length ? "Fixture Station 1" : null, since, until: UNTIL,
    last_reported_at: readings.at(-1)?.reported_at ?? null, readings, gaps: gaps(since),
    note: "A gap is more than 2 h without a report inside the window. Reports are sampled each time the ingest job runs, so very short-lived values may be missed.",
  };
}

const R = (iso: string, pm25: number | null, pm10: number | null): HistoryReading => ({ reported_at: iso, pm25, pm10 });

// Three reports with a 6 h silence between the 2nd and 3rd, and nothing before the 1st.
const WITH_GAPS = (hours = 24) => history(hours, [
  R("2026-12-18T18:12:00+00:00", 150, 270),
  R("2026-12-18T19:12:00+00:00", 150, 270),
  R("2026-12-19T01:12:00+00:00", 150, 270),
], (since) => [
  { from: since, to: "2026-12-18T18:12:00+00:00", hours: +(((Date.parse("2026-12-18T18:12:00Z") - Date.parse(since)) / 3_600_000).toFixed(1)) },
  { from: "2026-12-18T19:12:00+00:00", to: "2026-12-19T01:12:00+00:00", hours: 6.0 },
]);

// One report, then silent now; it has no PM10.
const SILENT = history(24, [R("2026-12-18T20:00:00+00:00", 120, null)], (since) => [
  { from: since, to: "2026-12-18T20:00:00+00:00", hours: 17.5 },
  { from: "2026-12-18T20:00:00+00:00", to: null, hours: 6.5 },
]);

// Nothing stored: same answer for an unknown id, a never-collected station, or an empty DynamoDB query.
const EMPTY = history(24, [], (since) => [{ from: since, to: null, hours: 24.0 }]);

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function serve(...bodies: (History | ((url: URL) => Response) | Response)[]) {
  let call = 0;
  const fn = vi.fn(async (input: RequestInfo | URL) => {
    const b = bodies[Math.min(call++, bodies.length - 1)];
    if (b instanceof Response) return b;
    return typeof b === "function" ? b(new URL(String(input))) : json(b);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

function show() {
  return render(<StationHistory stationId="fx-1" stationName="Fixture Station 1" timeZone="Asia/Kolkata" nowMs={NOW} />);
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("StationHistory", () => {
  it("asks /history for this station over 24 h, showing loading first", async () => {
    const fetchFn = serve(WITH_GAPS());
    show();
    expect(screen.getByText("Loading history…")).toBeTruthy();
    await screen.findByText(/3 reports stored in the last 24 h/);
    const url = new URL(String((fetchFn.mock.calls[0] as unknown[])[0]));
    expect(url.pathname).toBe("/history");
    expect(url.searchParams.get("station")).toBe("fx-1");
    expect(url.searchParams.get("hours")).toBe("24");
  });

  it("summarises the reports and never draws the line across a gap", async () => {
    serve(WITH_GAPS());
    const { container } = show();
    expect(await screen.findByText(/3 reports stored in the last 24 h · last reported 1 h 18 min ago/)).toBeTruthy();
    expect(screen.getByText(/Nothing stored before/)).toBeTruthy();
    expect(screen.getByText("PM2.5 reports from Fixture Station 1")).toBeTruthy();
    expect(screen.getByText(/Measured by the station \(not a forecast\)/)).toBeTruthy();
    expect(container.querySelectorAll(".hist__gap")).toHaveLength(2);
    // 18:12-19:12 is one line; 01:12 comes after the 6 h gap, so it stands alone as a dot.
    expect(container.querySelectorAll("polyline")).toHaveLength(1);
    expect(container.querySelectorAll(".hist__dot")).toHaveLength(3);
    expect(screen.queryByText(/No report since/)).toBeNull(); // last report 1.3 h ago: not silent
  });

  it("lists reports and gaps in time order in the table view", async () => {
    serve(WITH_GAPS());
    show();
    await screen.findByText(/3 reports stored/);
    fireEvent.click(screen.getByRole("button", { name: "Show as table" }));
    const rows = screen.getAllByRole("row").slice(1).map((r) => r.textContent);
    expect(rows).toHaveLength(5);
    expect(rows[0]).toContain("No report for 15.7 h");
    expect(rows[1]).toContain("150");
    expect(rows[3]).toContain("No report for 6.0 h");
  });

  it("warns when the station is silent now and shows a lone report as a dot", async () => {
    serve(SILENT);
    const { container } = show();
    expect(await screen.findByText(/No report since .* \(6 h 30 min ago\)/)).toBeTruthy();
    expect(screen.getByText(/1 report stored in the last 24 h/)).toBeTruthy();
    expect(container.querySelectorAll("polyline")).toHaveLength(0);
    expect(container.querySelectorAll(".hist__dot")).toHaveLength(1);
  });

  it("says so when a pollutant is missing, and keeps the table for the other one", async () => {
    serve(SILENT);
    show();
    await screen.findByText(/1 report stored/);
    fireEvent.click(screen.getByRole("button", { name: "PM10" }));
    expect(screen.getByText(/This station reported no PM10 in this range/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Show as table" }));
    expect(screen.getAllByRole("row").some((r) => r.textContent?.includes("120"))).toBe(true);
  });

  it("explains an empty history without drawing an empty chart", async () => {
    serve(EMPTY);
    show();
    expect(await screen.findByText(/No reports from this station were stored in the last 24 h/)).toBeTruthy();
    expect(screen.queryByRole("figure")).toBeNull();
    expect(screen.queryByRole("button", { name: "Show as table" })).toBeNull();
  });

  it("shows the API's error message and retries on request", async () => {
    const fetchFn = serve(
      json({ error: { code: "store_unavailable", message: "DynamoDB query failed: ThrottlingException" } }, 503),
      WITH_GAPS(),
    );
    show();
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("DynamoDB query failed: ThrottlingException");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/3 reports stored/)).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(fetchFn).toHaveBeenCalledTimes(2);
  });

  it("explains a network failure", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    show();
    expect((await screen.findByRole("alert")).textContent).toMatch(/Can't reach the API at/);
  });

  it("refetches when the range changes", async () => {
    const fetchFn = serve((url) => json(WITH_GAPS(Number(url.searchParams.get("hours")))));
    show();
    await screen.findByText(/in the last 24 h/);
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "168" } });
    expect(await screen.findByText(/in the last 7 days/)).toBeTruthy();
    await waitFor(() => expect(fetchFn).toHaveBeenCalledTimes(2));
    expect(new URL(String((fetchFn.mock.calls[1] as unknown[])[0])).searchParams.get("hours")).toBe("168");
  });

  it("steps through reports from the keyboard", async () => {
    serve(WITH_GAPS());
    const { container } = show();
    await screen.findByText(/3 reports stored/);
    const area = container.querySelector(".hist__area") as HTMLElement;
    fireEvent.keyDown(area, { key: "End" });
    const tip = screen.getByRole("status");
    expect(tip.textContent).toContain("PM2.5 150 µg/m³");
    expect(tip.textContent).toContain("Today 06:42");
    expect(tip.textContent).toContain("PM10 270");
  });
});
