import { useCallback, useEffect, useRef, useState } from 'react';

export interface Resource<T> {
  data: T | undefined;
  error: unknown;
  /** True until the first load settles. */
  loading: boolean;
  /** True while reloading with earlier data still on screen. */
  refreshing: boolean;
  reload: () => void;
  /** Replace the data locally, for example after a successful save. */
  setData: (value: T | undefined | ((previous: T | undefined) => T | undefined)) => void;
}

/**
 * Load something when the component mounts and whenever `deps` change.
 *
 * The previous result stays visible while a reload is in flight, and a
 * response that arrives after the inputs changed is dropped.
 */
export function useResource<T>(load: (signal: AbortSignal) => Promise<T>, deps: readonly unknown[], enabled = true): Resource<T> {
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(enabled);
  const [version, setVersion] = useState(0);
  const loadRef = useRef(load);
  loadRef.current = load;
  const hasData = useRef(false);

  useEffect(() => {
    if (!enabled) {
      setPending(false);
      return undefined;
    }
    const controller = new AbortController();
    setPending(true);
    loadRef.current(controller.signal).then(
      (value) => {
        if (controller.signal.aborted) return;
        hasData.current = true;
        setData(value);
        setError(null);
        setPending(false);
      },
      (reason: unknown) => {
        if (controller.signal.aborted) return;
        setError(reason);
        setPending(false);
      },
    );
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, version, enabled]);

  const reload = useCallback(() => setVersion((value) => value + 1), []);

  return {
    data,
    error,
    loading: pending && !hasData.current,
    refreshing: pending && hasData.current,
    reload,
    setData,
  };
}
