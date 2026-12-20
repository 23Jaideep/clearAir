import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { FinderGround, FinderResponse, PlacesResponse } from "../types";
import { GroundFinder } from "./GroundFinder";

// Shaped like real GET /finder and GET /places responses (docs/api.md); every value is made up.
const NOW = Date.parse("2026-12-20T08:30:00Z"); // 14:00 IST

function ground(rank: number, over: Partial<FinderGround> = {}): FinderGround {
  return {
    rank, name: `Test Ground ${rank}`, named: true, distance_km: rank * 1.2, lat: 28.6, lon: 77.2, kind: "pitch",
    area: "Test Area", access: null, osm_url: "https://www.openstreetmap.org/way/1", aqi: 150 + rank, aqi_low: 120,
    aqi_high: 190, category: "Moderate", dominant: "pm25", verdict: "Caution", confidence: 0.5, confidence_label: "Medium",
    forecast_cell: "28.6,77.2", tied_with: 0,
    hourly: [
      { time: "2026-12-20T13:30:00+05:30", pm25: 61.2, pm10: 110.0, aqi: 140 },
      { time: "2026-12-20T14:30:00+05:30", pm25: 70.0, pm10: 120.5, aqi: 151 },
    ],
    ...over,
  };
}

function finderBody(over: Partial<FinderResponse> = {}): FinderResponse {
  return {
    data_mode: "live", outcome: "ok", message: "",
    window: { date: "2026-12-20", start: "2026-12-20T14:00:00+05:30", end: "2026-12-20T16:00:00+05:30", hours: 2, lead_h: 0, timezone: "Asia/Kolkata" },
    search: { lat: 28.6, lon: 77.2, radius_km: 10, searched_km: 10, complete: true, places_scanned: 40, cached: false, warnings: [] },
    counts: { found: 3, rated: 3, not_rated: 0, shown: 3 },
    results: [ground(1), ground(2, { tied_with: 1, name: "Unnamed cricket ground, Test Area", named: false }), ground(3, { access: "private" })],
    notes: ["Only places tagged for cricket in OpenStreetMap are found. Open recreation grounds with no sport tag are missed."],
    forecast: { kind: "modelled", source: "open-meteo", model: "CAMS (via Open-Meteo)", fetched_at: null, covers_until: "2026-12-22T05:30:00+05:30" },
    labels: {
      data: "Modelled forecast (CAMS via Open-Meteo), not a station reading.",
      confidence: "Heuristic: forecast lead-time factor × 0.5.",
      tie: "Same forecast cell as another ground.",
    },
    aqi_standard: "naqi", aqi_method_note: "Indicative India NAQI from hourly PM values.",
    attribution: ["Powered by Geoapify · © OpenStreetMap contributors", "Air quality: Open-Meteo.com (CC BY 4.0)"],
    ...over,
  };
}

const PLACES: PlacesResponse = {
  data_mode: "live", query: "Dadar", cached: false, attribution: "Powered by Geoapify · © OpenStreetMap contributors",
  places: [
    { name: "Dadar", label: "Dadar, Dadar West, Mumbai, MH, India", lat: 19.019, lon: 72.843, kind: "amenity", city: "Mumbai", state: "Maharashtra" },
    { name: "Dadar East", label: "Dadar East, Mumbai, MH, India", lat: 19.016, lon: 72.852, kind: "amenity", city: "Mumbai", state: "Maharashtra" },
  ],
};

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function serve(routes: { places?: () => Response; finder?: () => Response }) {
  const fn = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input));
    if (url.pathname.endsWith("/places")) return routes.places ? routes.places() : json(PLACES);
    if (url.pathname.endsWith("/finder")) return routes.finder ? routes.finder() : json(finderBody());
    return json({ error: { code: "not_found", message: "no" } }, 404);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

function show(nowMs = NOW, demo = false) {
  return render(<GroundFinder nowMs={nowMs} demo={demo} />);
}

async function pickDadar() {
  fireEvent.change(screen.getByLabelText("Place or landmark"), { target: { value: "Dadar" } });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  fireEvent.click(await screen.findByRole("button", { name: "Dadar, Dadar West, Mumbai, MH, India" }));
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("date and time choices", () => {
  it("shows today only, read-only", () => {
    show();
    const date = screen.getByLabelText(/Date/) as HTMLInputElement;
    expect(date.value).toBe("2026-12-20");
    expect(date.disabled && date.readOnly).toBe(true);
    expect(date.min).toBe("2026-12-20");
    expect(date.max).toBe("2026-12-20");
    expect(screen.getByText(/Today only/)).toBeTruthy();
  });

  it("offers only future start times and follows the practice length", () => {
    show();
    const start = screen.getByLabelText("Start (IST)") as HTMLSelectElement;
    const labels = () => Array.from(start.options).map((o) => o.textContent);
    expect(labels()[0]).toBe("14:00–16:00");
    expect(labels()).not.toContain("13:00–15:00");
    expect(labels().at(-1)).toBe("22:00–00:00");
    fireEvent.click(screen.getByRole("button", { name: "3 h" }));
    expect(labels().at(-1)).toBe("21:00–00:00");
  });

  it("says when no slot is left today", () => {
    show(Date.parse("2026-12-20T18:10:00Z")); // 23:40 IST
    expect((screen.getByLabelText("Start (IST)") as HTMLSelectElement).disabled).toBe(true);
    expect(screen.getByText("No times left today")).toBeTruthy();
    for (const h of ["1 h", "2 h", "3 h"]) expect((screen.getByRole("button", { name: h }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("choosing a place", () => {
  it("needs a place before searching", () => {
    show();
    expect((screen.getByRole("button", { name: "Find grounds" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText("Choose a place first.")).toBeTruthy();
  });

  it("lets the captain pick between same-named places by full address", async () => {
    serve({});
    show();
    await pickDadar();
    expect(screen.getByText(/Searching around/).textContent).toContain("Dadar, Dadar West, Mumbai");
    expect((screen.getByRole("button", { name: "Find grounds" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("rejects very short queries without calling the API", () => {
    const fetch = serve({});
    show();
    fireEvent.change(screen.getByLabelText("Place or landmark"), { target: { value: "ab" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(screen.getByRole("alert").textContent).toContain("at least 3");
    expect(fetch).not.toHaveBeenCalled();
  });

  it("shows a place-search failure", async () => {
    serve({ places: () => json({ data_mode: "live", query: "x", places: [], error: { code: "places_unavailable", message: "Place search is unavailable; try again shortly." } }, 503) });
    show();
    fireEvent.change(screen.getByLabelText("Place or landmark"), { target: { value: "Dadar" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Place search is unavailable");
  });

  it("uses the device location", () => {
    vi.stubGlobal("navigator", { ...navigator, geolocation: {
      getCurrentPosition: (ok: PositionCallback) => ok({ coords: { latitude: 28.63, longitude: 77.21, accuracy: 40 } } as GeolocationPosition),
    } });
    show();
    fireEvent.click(screen.getByRole("button", { name: "Use my location" }));
    expect(screen.getByText(/Searching around/).textContent).toContain("Your location (within about 40 m)");
  });

  it("explains a denied location permission", () => {
    vi.stubGlobal("navigator", { ...navigator, geolocation: {
      getCurrentPosition: (_ok: PositionCallback, fail: PositionErrorCallback) =>
        fail({ code: 1, PERMISSION_DENIED: 1 } as GeolocationPositionError),
    } });
    show();
    fireEvent.click(screen.getByRole("button", { name: "Use my location" }));
    expect(screen.getByRole("alert").textContent).toContain("permission was denied");
  });
});

describe("results", () => {
  it("sends today's window and shows labelled, ranked grounds", async () => {
    const fetch = serve({});
    show();
    await pickDadar();
    fireEvent.click(screen.getByRole("button", { name: "Find grounds" }));
    await screen.findByText("Test Ground 1");

    const url = new URL(String(fetch.mock.calls.at(-1)![0]));
    expect(url.pathname).toMatch(/\/finder$/);
    expect(Object.fromEntries(url.searchParams)).toEqual({
      lat: "19.01900", lon: "72.84300", radius_km: "10", start: "14", hours: "2", date: "2026-12-20",
    });

    const cards = screen.getAllByRole("article");
    expect(cards).toHaveLength(3);
    expect(within(cards[0]).getByText("AQI 151")).toBeTruthy();
    expect(within(cards[0]).getByText("Plausible range", { exact: false })).toBeTruthy();
    expect(within(cards[0]).getByText("Heuristic")).toBeTruthy();
    expect(within(cards[1]).getByText("Same forecast as 1 other ground")).toBeTruthy();
    expect(within(cards[1]).getByText(/no name on the map/)).toBeTruthy();
    expect(within(cards[2]).getByText("Access: private")).toBeTruthy();
    expect(screen.getByText(/Forecast, not measured:/).parentElement!.textContent).toContain("not a station reading");
    expect(screen.getByText(/recreation grounds/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Powered by Geoapify" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "© OpenStreetMap contributors" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open-Meteo.com" })).toBeTruthy();
  });

  it("labels fixture data as made up", async () => {
    serve({ finder: () => json(finderBody({ data_mode: "fixture", fixture_note: "Made-up grounds and made-up forecast values for testing." })) });
    show();
    await pickDadar();
    fireEvent.click(screen.getByRole("button", { name: "Find grounds" }));
    expect((await screen.findByRole("note")).textContent).toContain("Made-up data.");
  });

  it("recommends nothing when the forecast is incomplete", async () => {
    serve({ finder: () => json(finderBody({
      outcome: "insufficient_data", results: [], counts: { found: 3, rated: 0, not_rated: 3, shown: 0 },
      message: "The forecast doesn't cover this whole window yet, so no ground is recommended.",
    })) });
    show();
    await pickDadar();
    fireEvent.click(screen.getByRole("button", { name: "Find grounds" }));
    expect((await screen.findByRole("status")).textContent).toContain("no ground is recommended");
    expect(screen.queryAllByRole("article")).toHaveLength(0);
    expect(screen.getByText(/3 not rated because the forecast is incomplete/)).toBeTruthy();
  });

  it("shows a provider outage from a 503 body", async () => {
    serve({ finder: () => json(finderBody({
      outcome: "forecast_unavailable", results: [], counts: { found: 2, rated: 0, not_rated: 0, shown: 0 },
      message: "The air-quality forecast couldn't be fetched, so no ground can be recommended. Try again shortly.",
      error: { code: "forecast_unavailable", message: "x" },
    }), 503) });
    show();
    await pickDadar();
    fireEvent.click(screen.getByRole("button", { name: "Find grounds" }));
    expect((await screen.findByRole("alert")).textContent).toContain("couldn't be fetched");
  });

  it("shows the API's message for a rejected request", async () => {
    serve({ finder: () => json({ error: { code: "start_in_past", message: "That start time has already passed." } }, 400) });
    show();
    await pickDadar();
    fireEvent.click(screen.getByRole("button", { name: "Find grounds" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Couldn't search: That start time has already passed.");
  });

  it("notes when every ground is rated Avoid", async () => {
    serve({ finder: () => json(finderBody({ results: [ground(1, { verdict: "Avoid", category: "Very Poor" })] })) });
    show();
    await pickDadar();
    fireEvent.click(screen.getByRole("button", { name: "Find grounds" }));
    expect(await screen.findByText(/listed least polluted first/)).toBeTruthy();
  });
});

describe("offline demo", () => {
  it("explains the finder needs live data and makes no calls", () => {
    const fetch = serve({});
    show(NOW, true);
    expect(screen.getByText(/isn't part of the offline demo/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Find grounds" })).toBeNull();
    expect(fetch).not.toHaveBeenCalled();
  });
});

it("waits for results before clearing busy state", async () => {
  serve({});
  show();
  await pickDadar();
  fireEvent.click(screen.getByRole("button", { name: "Find grounds" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "Find grounds" })).toBeTruthy());
});
