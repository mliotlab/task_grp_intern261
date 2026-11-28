import { useEffect, useRef } from "react";

/** Poll interval for document and job status. Short in unit tests so they finish quickly. */
export const POLL_INTERVAL_MS = import.meta.env.MODE === "test" ? 30 : 2000;

/**
 * Calls `fn` every `intervalMs` while `enabled` is true. The next call is scheduled only after
 * the previous one settles, so slow responses never overlap.
 */
export function usePolling(
  fn: () => Promise<unknown> | void,
  enabled: boolean,
  intervalMs: number = POLL_INTERVAL_MS,
): void {
  const fnRef = useRef(fn);
  useEffect(() => {
    fnRef.current = fn;
  });

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;

    const tick = async () => {
      try {
        await fnRef.current();
      } catch {
        // The caller shows errors; keep polling so a transient failure recovers.
      }
      if (!cancelled) timer = setTimeout(tick, intervalMs);
    };

    timer = setTimeout(tick, intervalMs);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [enabled, intervalMs]);
}
