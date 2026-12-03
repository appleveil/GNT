import { useCallback, useEffect, useRef, useState } from 'react';
import { useFocusEffect } from '@react-navigation/native';
import { api } from '../api/client';
import { readApiError } from '../api/errors';

/**
 * GET a path with loading / error / pull-to-refresh state. Refetches whenever
 * the screen regains focus (so a screen reflects changes made on the one above
 * it), keeping the previous data visible while it reloads. Pass `null` as the
 * path to skip fetching (e.g. until a dependency is known).
 */
export function useApi<T>(path: string | null, params?: Record<string, unknown>) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(path !== null);
  const [refreshing, setRefreshing] = useState(false);
  const seq = useRef(0);
  const paramsKey = JSON.stringify(params ?? {});

  const load = useCallback(async () => {
    if (path === null) return;
    const mine = ++seq.current;
    try {
      const result = await api.get<T>(path, params);
      if (mine !== seq.current) return; // a newer request superseded this one
      setData(result);
      setError(null);
    } catch (err) {
      if (mine !== seq.current) return;
      setError(readApiError(err).message);
    } finally {
      if (mine === seq.current) {
        setLoading(false);
        setRefreshing(false);
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, paramsKey]);

  useEffect(() => {
    setLoading(path !== null);
    setData(null);
  }, [path, paramsKey]);

  useFocusEffect(
    useCallback(() => {
      load();
    }, [load]),
  );

  const refresh = useCallback(() => {
    setRefreshing(true);
    return load();
  }, [load]);

  return { data, error, loading, refreshing, refresh, reload: load, setData };
}
