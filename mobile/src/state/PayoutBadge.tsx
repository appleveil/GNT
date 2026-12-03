import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { AppState } from 'react-native';
import { api } from '../api/client';

/**
 * Count of payouts awaiting the Owner (PENDING_APPROVAL + TRANSFER_FAILED) —
 * drives the Payouts tab badge. Refreshed on mount, whenever the app returns
 * to the foreground, and by anything that changes it (approve / decline).
 */
const PayoutBadgeContext = createContext<{ count: number; refresh: () => Promise<void> }>({
  count: 0,
  refresh: async () => {},
});

export function PayoutBadgeProvider({ children }: { children: React.ReactNode }) {
  const [count, setCount] = useState(0);

  const refresh = useCallback(async () => {
    try {
      const data = await api.get<{ count: number }>('/transactions/pending-payouts-count/');
      setCount(data.count);
    } catch {
      /* a stale badge is better than an error on every screen */
    }
  }, []);

  useEffect(() => {
    refresh();
    const sub = AppState.addEventListener('change', (state) => {
      if (state === 'active') refresh();
    });
    return () => sub.remove();
  }, [refresh]);

  const value = useMemo(() => ({ count, refresh }), [count, refresh]);
  return <PayoutBadgeContext.Provider value={value}>{children}</PayoutBadgeContext.Provider>;
}

export const usePayoutBadge = () => useContext(PayoutBadgeContext);
