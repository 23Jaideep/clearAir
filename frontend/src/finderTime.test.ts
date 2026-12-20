import { describe, expect, it } from "vitest";
import { hourLabel, istHourMs, istToday, startOptions } from "./finderTime";

const at = (iso: string) => Date.parse(iso);

describe("finder time rules (IST, today only)", () => {
  it("uses the IST date, which can differ from the UTC date", () => {
    expect(istToday(at("2026-12-20T08:30:00Z"))).toBe("2026-12-20");
    expect(istToday(at("2026-12-20T19:00:00Z"))).toBe("2026-12-21"); // 00:30 IST
    expect(istToday(at("2026-12-20T18:29:00Z"))).toBe("2026-12-20"); // 23:59 IST
  });

  it("converts IST hours to instants", () => {
    expect(new Date(istHourMs(at("2026-12-20T08:30:00Z"), 15)).toISOString()).toBe("2026-12-20T09:30:00.000Z");
  });

  it("offers only future starts whose window ends by midnight", () => {
    const now = at("2026-12-20T08:30:00Z"); // 14:00 IST exactly
    expect(startOptions(now, 1)).toEqual([14, 15, 16, 17, 18, 19, 20, 21, 22, 23]);
    expect(startOptions(now, 2)).toEqual([14, 15, 16, 17, 18, 19, 20, 21, 22]);
    expect(startOptions(now, 3)).toEqual([14, 15, 16, 17, 18, 19, 20, 21]);
    expect(startOptions(now + 1000, 1)[0]).toBe(15); // 14:00 has just passed
  });

  it("has nothing left late at night", () => {
    expect(startOptions(at("2026-12-20T18:10:00Z"), 1)).toEqual([]); // 23:40 IST
    expect(startOptions(at("2026-12-20T18:31:00Z"), 1)[0]).toBe(1);   // 00:01 IST: a new day
  });

  it("labels hours", () => {
    expect(hourLabel(7)).toBe("07:00");
    expect(hourLabel(24)).toBe("00:00");
  });
});
