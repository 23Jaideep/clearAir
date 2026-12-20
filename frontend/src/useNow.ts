import { useEffect, useReducer } from "react";

/**
 * Current time in ms, shifted by `offsetMs`, re-rendering every `everyMs` so "x min ago" labels keep ageing.
 * The time is computed during render, so a new offset (e.g. a demo snapshot's recording time) applies at once.
 */
export function useNow(offsetMs = 0, everyMs = 30_000): number {
  const [, tick] = useReducer((n: number) => n + 1, 0);
  useEffect(() => {
    const id = window.setInterval(tick, everyMs);
    return () => window.clearInterval(id);
  }, [everyMs]);
  return Date.now() + offsetMs;
}
