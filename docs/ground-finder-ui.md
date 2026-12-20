# Smart Ground Finder: frontend handover

Branch `feature/ground-finder-ui` (worktree `clearAir-ground-finder`). Frontend only. **Every value in the finder is mock data.** There are no real places, grounds or air-quality numbers, and nothing calls a backend, geocoder or Places API.

Not committed or pushed. `main` and the deployed site are unchanged.

## 1. What was built

- A new **"Find a ground"** view, opened from a header tab or `?view=finder`. The existing "Compare our grounds" dashboard works as before.
- **Search:** location (free text), date, start time, end time and radius (5/10/15/25 km, default 10).
- **Results:**
  - a ranked list of cards beside a Leaflet map;
  - on screens narrower than 860 px, a List/Map toggle shows one at a time;
  - selecting a card highlights its marker, and selecting a marker highlights and scrolls to its card.
- **Each card shows:**
  - rank and name;
  - sport types and distance;
  - AQI category (icon + label, never colour alone);
  - predicted PM2.5 and PM10 with their ranges;
  - forecast summary and the recommendation reason;
  - reliability (pips + label + reasons) and the forecast's age.
- **Map:**
  - OpenStreetMap tiles with the "© OpenStreetMap contributors" credit;
  - a dashed circle for the radius;
  - markers numbered by rank and coloured by forecast category;
  - a grey dashed "?" marker for grounds with no forecast.
  - The map loads lazily (about 45 kB gzipped). If it fails to load, the list still works.
- **Sort:** "Recommended" keeps the backend's `rank` order, with unranked grounds last. "Nearest" sorts by distance. The frontend never computes a ranking of its own.
- **Shareable URL:** `?view=finder&q=…&date=…&start=…&end=…&r=…&mock=…` runs the search when the page opens.

## 2. Files

| File | What it is |
|---|---|
| `frontend/src/finder/types.ts` | **Proposed** data contract (`contract_version: "proposal-0"`) |
| `frontend/src/finder/client.ts` | `FinderClient` interface (the integration point) and the mock client |
| `frontend/src/finder/mock.ts` | Mock responses for 8 scenarios, all marked `mock: true` |
| `frontend/src/finder/logic.ts` | Form validation, sorting, formatting (pure functions) |
| `frontend/src/finder/GroundFinder.tsx` | Container: state, URL, results layout |
| `frontend/src/finder/SearchForm.tsx` | The search form with field errors |
| `frontend/src/finder/ResultCard.tsx` | Ranked card and `ReliabilityBadge` |
| `frontend/src/finder/GroundMap.tsx` | Leaflet map (lazily loaded) |
| `frontend/src/finder/FinderStates.tsx` | Idle, loading, error, not found, choose a place, nothing in radius, map failure |
| `frontend/src/finder/finder.css` | Styles; uses the app's existing colour tokens, no new colours |
| `frontend/src/finder/*.test.ts(x)` | Tests |
| `frontend/src/App.tsx` | Split into `App` (theme, header, view tabs) and `AirDashboard` (the old page, unchanged in behaviour) |
| `frontend/package.json`, `package-lock.json` | Added `leaflet`, `react-leaflet`, `@types/leaflet` |

No backend, infrastructure, Lambda or provider files were touched.

## 3. Screen states

| State | What the user sees |
|---|---|
| Idle | Short explanation of what the finder does |
| Invalid input | Error under the field, `aria-invalid`, focus moves to the first bad field. Checks: location needed, date today to 5 days ahead, end after start, window not already over today, radius 1–50 km |
| Loading | Spinner: "Finding grounds near X…" |
| Several matching places | List of candidates; picking one searches by its coordinates |
| Place not found | "We couldn't find 'X'" with suggestions |
| No grounds in radius | "No grounds found within 10 km" with a "Search within 15 km" button |
| Results | Summary line, list, map, legend, data credits |
| Some forecasts missing | Yellow banner "No forecast for 2 of 4 grounds"; those cards say "No forecast for this window … Missing data is not treated as clean air", show no numbers or category, and are listed last |
| No forecasts at all | Banner: none ranked, listed by distance |
| Old forecast | "Forecast issued 7 h ago" with a freshness dot (thresholds 2/6/12 h, the same as the dashboard) |
| Network or server error | Error panel with "Try again" |
| Map or tiles fail | Message in place of the map; the list is unaffected |
| Mock data | "Sample data" banner on every result plus a "Sample data (mock)" label in the toolbar |

## 4. Data contract (proposal for the backend owner to accept or change)

Full types are in `frontend/src/finder/types.ts`. In short:

- **Request:** `location` (text, or lat/lon/label after choosing a candidate), `date` (YYYY-MM-DD, IST), `start`, `end` (HH:MM) and `radius_km`. The endpoint shape is the backend owner's call; something like `GET /grounds/search?q=|lat=&lon=&date=&start=&end=&radius_km=`.
- **Response:**
  - `status`: `ok | ambiguous_location | location_not_found`;
  - `query`: echo of the request plus `resolved` location and `timezone`;
  - `candidates[]` when ambiguous;
  - `aqi_standard`, `generated_at`, `notices[]`, `attribution[]`, `mock?`;
  - `grounds[]`, each with:
    - `id`, `name`, `sport_types[]`, `location`, `distance_km`, `address?`, `source{provider, attribution}`;
    - `rank` (number or null) and `recommendation_reason`;
    - `forecast{status ok|partial|unavailable, error_code, issued_at, pm25, pm10, aqi_category, summary}`, where `pm25` and `pm10` are `{value, low, high, unit}` or null;
    - `reliability{level high|medium|low|unknown, reasons[], nearest_station_km, data_age_minutes}`.
- **Errors:** non-2xx responses with `{ "error": { "code", "message" } }`.

**Rules the UI depends on:**
1. A missing value is `null`, never `0`.
2. `rank` and `recommendation_reason` come from the backend; the ranking formula is not decided here.
3. Unavailable forecasts get `rank: null`.
4. `error_code` uses the existing `PROVIDER_ERRORS` keys where possible.

## 5. Connecting the real API (for the backend developer)

1. Agree the contract (section 4), then update `types.ts` if it changes.
2. Write an HTTP client that implements `FinderClient.search` in `client.ts`, mapping errors to `FinderError("network" | "http" | "parse")`. The existing `src/api.ts` is the pattern to follow, and `VITE_API_URL` is already configured.
3. In `GroundFinder.tsx`, use the real client by default. Keep the mock client and its scenario selector behind `?demo=1`, so the offline demo keeps working.
4. Remove the "Preview" chip from the tab, and remove the "Sample data (mock)" label when the data is live.
5. Before production, choose a map tile provider. OSM's own tile servers allow only light use (see the OSM tile usage policy). `VITE_MAP_TILE_URL` and `VITE_MAP_TILE_ATTRIBUTION` override the defaults.

## 6. Tests

- Run: `cd frontend && npm test`. Result: **67 passed** (28 existing + 39 new); typecheck and build pass.
- `logic.test.ts` covers:
  - India-time dates;
  - every validation rule;
  - "never formats null/NaN as 0";
  - sort order;
  - checks on every mock scenario: marked as mock, unavailable means null values and null rank, `low ≤ value ≤ high`, radius respected.
- `GroundFinder.test.tsx` covers:
  - idle and default radius;
  - field errors and focus;
  - URL written and URL-driven search;
  - full card content;
  - missing forecasts never show a number or a clean category;
  - the no-forecast banner and distance sort;
  - card ↔ marker linking both ways;
  - widening the radius, choosing between places, place not found;
  - network and server errors with a retry that recovers;
  - switching scenario;
  - the App tab switch doesn't fetch dashboard data until you return to it.
- In jsdom the map is a stub. The real Leaflet map was checked in headless Chrome at desktop (1280 px) and phone (390 px) widths.

**Manual checklist for later:**
- keyboard tab through markers;
- screen reader reads the cards;
- dark theme on the map;
- high-contrast (forced-colours) mode;
- slow network on the lazy map;
- tile failure, by blocking `tile.openstreetmap.org`.

## 7. How to run it

```
cd clearAir-ground-finder/frontend
npm install
npm run dev
```

Then open `http://localhost:5173/?view=finder`, use the **Mock scenario** menu to switch states, enter any place and press **Find grounds**.

## 8. Open questions for the project owner and backend developer

- The forecast horizon: the form allows up to 5 days ahead (`MAX_DAYS_AHEAD` in `logic.ts`). Set it to the provider's real limit.
- Should the finder cover sports other than cricket? The UI takes any `sport_types`, with no filter yet.
- Reliability levels and reasons: the UI shows whatever the backend sends.
- Which map tile provider to use in production.
- The mock centre is placed over Delhi so the map has something to show. The tiles under it are real, but the markers are made up, and the banner says so.

## 9. Known limitations

- No real geocoding, Places lookup or forecast. Mock data only, as the brief required.
- There is no autocomplete on the location field; that needs a geocoding API.
- A selected marker shows a tooltip but no popup. All the details are on the card.

## 10. Repository state

- The worktree is on branch `feature/ground-finder-ui`, started from `main` at `8b89509`. All changes are uncommitted.
- The main checkout (`winterHacks`, branch `main`) was not modified.
- No other developer's files were touched. No Station History changes were found anywhere in this repository.
