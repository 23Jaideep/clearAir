import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import hardPart from "./demo/hard_part.json";
import providerDown from "./demo/provider_down.json";
import type { RecommendationResponse } from "./types";

function setUrl(search: string) {
  window.history.replaceState(null, "", `/${search}`);
}

function mockFetch(body: unknown, status = 200) {
  const fn = vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
  vi.stubGlobal("fetch", fn);
  return fn;
}

beforeEach(() => {
  localStorage.clear();
  vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} }));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  setUrl("");
});

describe("offline demo", () => {
  it("renders the recommendation, both charts and both grounds", async () => {
    setUrl("?demo=1&scenario=hard_part");
    render(<App />);
    const hero = await screen.findByRole("heading", { level: 2, name: /Practice at/ });
    expect(hero.textContent).toContain("Sample Ground A");
    expect(hero.textContent).toContain("13:30-15:30 today");
    expect(screen.getByText("Safer choice")).toBeTruthy();
    expect(screen.getByText("How sure are we about each ground?")).toBeTruthy();
    expect(screen.getByText(/Forecast by hour at/)).toBeTruthy();
    expect(screen.getAllByRole("article")).toHaveLength(2);
    expect(screen.getByText(/Made-up data\./)).toBeTruthy();
    expect(screen.getByText("Offline demo (recorded)")).toBeTruthy();
  });

  it("reads ages against the recording time, so the distant station is still 9 h old", async () => {
    setUrl("?demo=1&scenario=hard_part");
    render(<App />);
    await screen.findByRole("heading", { level: 2, name: /Practice at/ });
    expect(screen.getByText(/reported 18 min ago/)).toBeTruthy();
    expect(screen.getByText(/reported 9 h ago/)).toBeTruthy();
  });

  it("keeps ageing readings while the page stays open", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    setUrl("?demo=1&scenario=hard_part");
    render(<App />);
    await screen.findByText(/reported 18 min ago/);
    await act(async () => { vi.advanceTimersByTime(2 * 3_600_000); });
    // 18 min + 2 h: the next-door reading is now past the 2 h "fresh" limit.
    expect(screen.getByText(/Delayed · reported 2 h 18 min ago/)).toBeTruthy();
    expect(screen.getByText(/reported 11 h ago/)).toBeTruthy();
  });

  it("puts the chosen ground first and marks it", async () => {
    setUrl("?demo=1&scenario=hard_part");
    render(<App />);
    await screen.findByRole("heading", { level: 2, name: /Practice at/ });
    const [first] = screen.getAllByRole("article");
    expect(within(first).getByText("Recommended")).toBeTruthy();
  });

  it("offers a table view for each chart", async () => {
    setUrl("?demo=1&scenario=hard_part");
    render(<App />);
    await screen.findByRole("heading", { level: 2, name: /Practice at/ });
    const toggles = screen.getAllByRole("button", { name: "Show as table" });
    expect(toggles).toHaveLength(2);
    fireEvent.click(toggles[0]);
    expect(screen.getAllByRole("table").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Show chart" }).getAttribute("aria-pressed")).toBe("true");
  });

  it("shows no AQI guess when there is no measured data", async () => {
    setUrl("?demo=1&scenario=no_data");
    render(<App />);
    expect(await screen.findByText("Not enough measured data to compare grounds")).toBeTruthy();
    expect(screen.getByText(/Forecast only/)).toBeTruthy();
  });

  it("shows the unavailable screen when every provider is down", async () => {
    setUrl("?demo=1&scenario=provider_down");
    render(<App />);
    expect(await screen.findByText("Air-quality data is unavailable right now")).toBeTruthy();
    expect(screen.queryByText(/Practice at/)).toBeNull();
  });

  it("switches scenario from the toolbar", async () => {
    setUrl("?demo=1&scenario=hard_part");
    render(<App />);
    await screen.findByRole("heading", { level: 2, name: /Practice at/ });
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "no_data" } });
    expect(await screen.findByText("Not enough measured data to compare grounds")).toBeTruthy();
    expect(window.location.search).toContain("scenario=no_data");
  });
});

describe("API mode", () => {
  it("fetches /recommendation with the scenario", async () => {
    setUrl("?scenario=hard_part");
    const fetchFn = mockFetch({ ...hardPart, generated_at: new Date().toISOString() });
    render(<App />);
    await screen.findByRole("heading", { level: 2, name: /Practice at/ });
    const calledWith = String((fetchFn.mock.calls[0] as unknown[])[0]);
    expect(calledWith).toMatch(/\/recommendation\?scenario=hard_part$/);
    expect(screen.getByText("Fixture data (made up)")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Refresh" })).toBeTruthy();
  });

  it("shows stored data's collection time and any refresh failure", async () => {
    setUrl("");
    const now = Date.now();
    const data = structuredClone(hardPart) as RecommendationResponse;
    data.data_mode = "stored";
    delete data.scenario;
    data.generated_at = new Date(now).toISOString();
    data.last_ingest = { at: new Date(now - 12 * 60_000).toISOString(), ok: false, providers_ok: false };
    data.grounds[0].measured.status.warnings = ["refresh failing (rate_limited) since …; showing data collected 40 min ago"];
    mockFetch(data);
    render(<App />);
    await screen.findByRole("heading", { level: 2, name: /Practice at/ });
    expect(screen.getByText("Live data (collected on a schedule)")).toBeTruthy();
    expect(screen.getByText(/Collected 12 min ago \(some sources failed\)/)).toBeTruthy();
    expect(screen.getByText(/refresh failing \(rate_limited\)/)).toBeTruthy();
    expect(screen.queryByRole("combobox")).toBeNull(); // no scenario picker outside fixture data
  });

  it("says station data is unavailable rather than 'no station nearby' when the provider failed", async () => {
    setUrl("");
    const data = structuredClone(hardPart) as RecommendationResponse;
    data.generated_at = new Date().toISOString();
    for (const g of data.grounds) {
      g.measured.status = { source: "openaq", ok: false, error_code: "missing_api_key", message: "", warnings: [] };
      g.stations = [];
      g.silent_stations = [];
    }
    mockFetch(data);
    render(<App />);
    await screen.findByRole("heading", { level: 2, name: /Practice at/ });
    expect(screen.getAllByText(/Station data unavailable: no API key is configured for station data/)).toHaveLength(2);
    expect(screen.queryByText("No monitoring station within range.")).toBeNull();
  });

  it("treats a 503 with a body as data, not a crash", async () => {
    setUrl("");
    mockFetch(providerDown as RecommendationResponse, 503);
    render(<App />);
    expect(await screen.findByText("Air-quality data is unavailable right now")).toBeTruthy();
  });

  it("explains a network failure and offers the offline demo", async () => {
    setUrl("");
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    render(<App />);
    expect(await screen.findByText("Couldn't load air-quality data")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open the offline demo" }).getAttribute("href")).toBe("?demo=1");
  });

  it("keeps the last good data when a refresh fails", async () => {
    setUrl("");
    const good = { ...hardPart, generated_at: new Date().toISOString() };
    let fail = false;
    vi.stubGlobal("fetch", vi.fn(async () => {
      if (fail) throw new TypeError("Failed to fetch");
      return new Response(JSON.stringify(good), { status: 200 });
    }));
    render(<App />);
    await screen.findByRole("heading", { level: 2, name: /Practice at/ });
    fail = true;
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Refresh" })); });
    await waitFor(() => expect(screen.getByText(/Couldn't refresh/)).toBeTruthy());
    expect(screen.getByRole("heading", { level: 2, name: /Practice at/ })).toBeTruthy();
  });
});

describe("theme", () => {
  it("toggles and remembers the theme", async () => {
    setUrl("?demo=1");
    render(<App />);
    await screen.findByRole("heading", { level: 2, name: /Practice at/ });
    expect(document.documentElement.dataset.theme).toBe("light");
    fireEvent.click(screen.getByRole("button", { name: "Switch to dark theme" }));
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(localStorage.getItem("clearair-theme")).toBe("dark");
  });
});
