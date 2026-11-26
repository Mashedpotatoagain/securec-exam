import { useCallback, useEffect, useRef, useState } from 'react';

export interface Action {
  pending: boolean;
  error: unknown;
  /** Run a task. Resolves to its result, or `undefined` if it threw (the error is kept in `error`). */
  run: <T>(task: () => Promise<T>) => Promise<T | undefined>;
  reset: () => void;
}

/** Tracks one user-triggered request: busy state for the button, the error for a notice. */
export function useAction(): Action {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const run = useCallback(async <T,>(task: () => Promise<T>): Promise<T | undefined> => {
    setPending(true);
    setError(null);
    try {
      const result = await task();
      if (mounted.current) setPending(false);
      return result;
    } catch (reason) {
      if (mounted.current) {
        setError(reason);
        setPending(false);
      }
      return undefined;
    }
  }, []);

  const reset = useCallback(() => setError(null), []);

  return { pending, error, run, reset };
}
