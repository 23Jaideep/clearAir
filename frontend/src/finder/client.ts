// The seam between the Ground Finder UI and its data source.
// Phase 4 ships only the mock client. The backend owner adds the HTTP client once the
// API contract is agreed (see types.ts); the UI only depends on `FinderClient`.

import { MockHttpError, MockNetworkError, mockResponse, type MockScenario } from "./mock";
import type { FinderSearchRequest, FinderSearchResponse } from "./types";

export class FinderError extends Error {
  kind: "network" | "http" | "parse";
  constructor(kind: "network" | "http" | "parse", message: string) {
    super(message);
    this.name = "FinderError";
    this.kind = kind;
  }
}

export interface FinderClient {
  search(req: FinderSearchRequest, signal?: AbortSignal): Promise<FinderSearchResponse>;
}

export function createMockClient(scenario: () => MockScenario, opts: { delayMs?: number; now?: () => number } = {}): FinderClient {
  const delayMs = opts.delayMs ?? 450;
  const now = opts.now ?? Date.now;
  return {
    async search(req, signal) {
      if (delayMs > 0) {
        await new Promise<void>((resolve, reject) => {
          const t = setTimeout(resolve, delayMs);
          signal?.addEventListener("abort", () => { clearTimeout(t); reject(new DOMException("Aborted", "AbortError")); });
        });
      }
      try {
        return mockResponse(req, scenario(), now());
      } catch (e) {
        if (e instanceof MockNetworkError) throw new FinderError("network", "Couldn't reach the ground search service. Check your connection.");
        if (e instanceof MockHttpError) throw new FinderError("http", e.message);
        throw e;
      }
    },
  };
}
