import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { createMockClient } from "./client";
import { GroundFinder } from "./GroundFinder";
import type { MockScenario } from "./mock";

// Leaflet needs a real layout engine. The stub renders one button per marker so the
// card <-> marker selection can be tested; the real map is checked by hand (see docs).
vi.mock("./GroundMap", () => ({
  default: ({ grounds, selectedId, onSelect }: { grounds: { id: string; name: string }[]; selectedId: string | null; onSelect: (id: string) => void }) => (
    <div data-testid="map">
      {grounds.map((g) => (
        <button key={g.id} type="button" data-selected={g.id === selectedId} onClick={() => onSelect(g.id)}>marker {g.name}</button>
      ))}
    </div>
  ),
}));

let scenario: MockScenario = "results";
const client = () => createMockClient(() => scenario, { delayMs: 0 });

function setUrl(search: string) {
  window.history.replaceState(null, "", `/${search}`);
}

async function searchFor(place = "Sample place") {
  fireEvent.change(screen.getByLabelText("Location"), { target: { value: place } });
  fireEvent.click(screen.getByRole("button", { name: "Find grounds" }));
}

beforeEach(() => {
  scenario = "results";
  localStorage.clear();
  vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} }));
  // A fixed afternoon in India, so the default 16:00–18:00 window is in the future.
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-20T04:30:00Z"));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  setUrl("");
});

describe("search form", () => {
  it("starts idle with a 10 km default radius", () => {
    render(<GroundFinder client={client()} />);
    expect(screen.getByRole("heading", { name: /Find a ground with cleaner air/ })).toBeTruthy();
    expect((screen.getByLabelText("Radius") as HTMLSelectElement).value).toBe("10");
  });

  it("shows field errors and does not search when the input is invalid", () => {
    const c = client();
    const spy = vi.spyOn(c, "search");
    render(<GroundFinder client={c} />);
    fireEvent.change(screen.getByLabelText("End"), { target: { value: "15:00" } });
    fireEvent.click(screen.getByRole("button", { name: "Find grounds" }));
    expect(screen.getByText("Enter a place, area or address in India.")).toBeTruthy();
    expect(screen.getByText("End time must be after the start time.")).toBeTruthy();
    expect(screen.getByLabelText("Location").getAttribute("aria-invalid")).toBe("true");
    expect(document.activeElement).toBe(screen.getByLabelText("Location"));
    expect(spy).not.toHaveBeenCalled();
  });

  it("puts the search in the URL", async () => {
    render(<GroundFinder client={client()} />);
    await searchFor("Sample place");
    await screen.findAllByRole("article");
    const q = new URLSearchParams(window.location.search);
    expect(q.get("view")).toBe("finder");
    expect(q.get("q")).toBe("Sample place");
    expect(q.get("r")).toBe("10");
  });

  it("runs the search from a shared URL", async () => {
    setUrl("?view=finder&q=Sample%20place&date=2026-12-21&start=07:00&end=09:00&r=15&mock=results");
    render(<GroundFinder client={client()} />);
    expect(await screen.findByText(/within 15 km of/)).toBeTruthy();
    expect(screen.getByText(/07:00–09:00 tomorrow/)).toBeTruthy();
  });
});

describe("results", () => {
  it("lists ranked grounds with forecast, category, reason and reliability, marked as sample data", async () => {
    render(<GroundFinder client={client()} />);
    await searchFor();
    const cards = await screen.findAllByRole("article");
    expect(cards).toHaveLength(3);
    expect(screen.getByText("Sample data.")).toBeTruthy();
    const first = within(cards[0]);
    expect(first.getByLabelText("Rank 1")).toBeTruthy();
    expect(first.getByText("Sample Ground A")).toBeTruthy();
    expect(first.getByText("cricket")).toBeTruthy();
    expect(first.getByText("2.6 km away")).toBeTruthy();
    expect(first.getByText("Satisfactory")).toBeTruthy();
    expect(cards[0].textContent).toContain("78 µg/m³ range 66–92");
    expect(first.getByText(/Why:/)).toBeTruthy();
    expect(first.getByLabelText("High reliability")).toBeTruthy();
    expect(first.getByText(/Forecast issued 3 h ago/)).toBeTruthy();
  });

  it("never shows a missing forecast as a number or a clean category", async () => {
    scenario = "partial_forecast";
    render(<GroundFinder client={client()} />);
    await searchFor();
    const cards = await screen.findAllByRole("article");
    expect(screen.getByText(/No forecast for 2 of 4 grounds/)).toBeTruthy();
    const unranked = cards.filter((c) => within(c).queryByLabelText("Not ranked"));
    expect(unranked).toHaveLength(2);
    // Unranked grounds come after the ranked ones.
    expect(cards.slice(-2)).toEqual(unranked);
    for (const c of unranked) {
      expect(within(c).getByText("No forecast for this window")).toBeTruthy();
      expect(c.textContent).not.toMatch(/\d+ µg\/m³/);
      expect(c.textContent).not.toMatch(/Good|Satisfactory/);
      expect(within(c).getByLabelText("Reliability unknown")).toBeTruthy();
    }
  });

  it("explains when no ground has a forecast", async () => {
    scenario = "no_forecast";
    render(<GroundFinder client={client()} />);
    await searchFor();
    await screen.findAllByRole("article");
    expect(screen.getByText(/No forecast is available for any of these grounds/)).toBeTruthy();
    expect(screen.queryAllByLabelText(/^Rank \d/)).toHaveLength(0);
  });

  it("can sort by distance instead of the backend's rank", async () => {
    scenario = "partial_forecast";
    render(<GroundFinder client={client()} />);
    await searchFor();
    await screen.findAllByRole("article");
    const names = () => screen.getAllByRole("article").map((a) => within(a).getByRole("heading").textContent);
    expect(names()).toEqual(["Sample Ground A", "Sample Ground C", "Sample Ground D", "Sample Ground B"]);
    fireEvent.click(screen.getByRole("button", { name: "Nearest" }));
    expect(names()).toEqual(["Sample Ground A", "Sample Ground D", "Sample Ground B", "Sample Ground C"]);
    expect(screen.getByRole("button", { name: "Nearest" }).getAttribute("aria-pressed")).toBe("true");
  });

  it("links cards and map markers both ways", async () => {
    render(<GroundFinder client={client()} />);
    await searchFor();
    await screen.findByTestId("map");
    fireEvent.click(screen.getByRole("button", { name: "marker Sample Ground B" }));
    const cardB = screen.getAllByRole("article").find((a) => a.textContent?.includes("Sample Ground B"))!;
    expect(cardB.className).toContain("result--selected");
    fireEvent.click(within(screen.getAllByRole("article")[2]).getByRole("button", { name: "Sample Ground C" }));
    expect(screen.getByRole("button", { name: "marker Sample Ground C" }).getAttribute("data-selected")).toBe("true");
    expect(screen.getByRole("button", { name: "marker Sample Ground B" }).getAttribute("data-selected")).toBe("false");
  });
});

describe("other states", () => {
  it("offers a wider radius when nothing is found", async () => {
    scenario = "none_in_radius";
    render(<GroundFinder client={client()} />);
    await searchFor();
    expect(await screen.findByRole("heading", { name: "No grounds found within 10 km" })).toBeTruthy();
    scenario = "results";
    fireEvent.click(screen.getByRole("button", { name: "Search within 15 km" }));
    expect(await screen.findByText(/within 15 km of/)).toBeTruthy();
    expect((screen.getByLabelText("Radius") as HTMLSelectElement).value).toBe("15");
  });

  it("asks which place was meant, then searches the chosen one", async () => {
    scenario = "ambiguous_location";
    render(<GroundFinder client={client()} />);
    await searchFor("Rampur");
    expect(await screen.findByRole("heading", { name: /Which “Rampur” did you mean/ })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Rampur \(sample match 2\)/ }));
    expect(await screen.findByText(/of Rampur \(sample match 2\)/)).toBeTruthy();
  });

  it("says when a place can't be found", async () => {
    scenario = "location_not_found";
    render(<GroundFinder client={client()} />);
    await searchFor("Nowhere");
    expect(await screen.findByRole("heading", { name: "We couldn't find “Nowhere”" })).toBeTruthy();
  });

  it.each([["network_error", /Check your connection/], ["server_error", /returned an error/]] as const)(
    "shows %s with a retry that recovers", async (s, message) => {
      scenario = s;
      render(<GroundFinder client={client()} />);
      await searchFor();
      expect((await screen.findByRole("alert")).textContent).toMatch(message);
      scenario = "results";
      fireEvent.click(screen.getByRole("button", { name: "Try again" }));
      await waitFor(() => expect(screen.getAllByRole("article")).toHaveLength(3));
    });

  it("switches mock scenario and re-runs the last search (built-in mock client)", async () => {
    render(<GroundFinder />);
    await searchFor();
    await screen.findAllByRole("article");
    fireEvent.change(screen.getByLabelText("Mock scenario"), { target: { value: "none_in_radius" } });
    expect(await screen.findByRole("heading", { name: /No grounds found/ })).toBeTruthy();
  });
});

describe("app integration", () => {
  it("opens the finder from the header tab without touching the dashboard's data", async () => {
    const fetchSpy = vi.fn(async () => new Response("{}", { status: 500 }));
    vi.stubGlobal("fetch", fetchSpy);
    setUrl("?view=finder");
    render(<App />);
    expect(screen.getByRole("button", { name: /Find a ground/ }).getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("form", { name: "Find a ground" })).toBeTruthy();
    expect(fetchSpy).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Compare our grounds" }));
    expect(new URLSearchParams(window.location.search).get("view")).toBeNull();
    await waitFor(() => expect(fetchSpy).toHaveBeenCalled());
  });
});
