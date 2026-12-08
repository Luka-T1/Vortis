import { useEffect, useRef } from 'react';

export interface VisibilitySource {
  readonly hidden: boolean;
  addEventListener(type: 'visibilitychange', listener: () => void): void;
  removeEventListener(type: 'visibilitychange', listener: () => void): void;
}

/**
 * Call `run` now and every `ms` milliseconds while `source` is visible.
 * Polling stops while it is hidden and resumes with an immediate call when
 * it comes back. Returns a function that stops everything.
 */
export function startVisibleInterval(
  run: () => void,
  ms: number,
  source: VisibilitySource,
): () => void {
  let id: ReturnType<typeof setInterval> | null = null;
  const start = () => {
    if (id !== null) return;
    run();
    id = setInterval(run, ms);
  };
  const stop = () => {
    if (id === null) return;
    clearInterval(id);
    id = null;
  };
  const onVisibility = () => (source.hidden ? stop() : start());

  if (!source.hidden) start();
  source.addEventListener('visibilitychange', onVisibility);
  return () => {
    source.removeEventListener('visibilitychange', onVisibility);
    stop();
  };
}

/** Poll only while the page is visible, so background windows cost nothing. */
export function useVisibleInterval(
  callback: () => void,
  ms: number,
  enabled = true,
): void {
  const saved = useRef(callback);
  saved.current = callback;

  useEffect(() => {
    if (!enabled) return;
    return startVisibleInterval(() => saved.current(), ms, document);
  }, [ms, enabled]);
}
