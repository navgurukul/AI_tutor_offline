import { useCallback, useEffect, useState } from 'react';
import { getOnlineStatus, setOnlineSwitch, type OnlineStatus } from '../../api/endpoints/online';

// How often the status is asked again while nothing happens.
const POLL_MS = 15_000;

export type OnlineState = {
  switchable: boolean
  // The switch is on.
  enabled: boolean
  // The online model is enabled when switchable, with a network and the backend ready.
  online: boolean
}

/**
 * The Online/Offline switch and whether answers come from the online model now. Null until the
 * first answer from the backend. Asked again every 15 s, when the network comes or goes, and
 * whenever `refresh` changes (after each answer, so a fallback to the laptop's model shows at
 * once). `setEnabled` flips the switch.
 */
export function useOnline(refresh: unknown): {
  state: OnlineState | null
  setEnabled: (enabled: boolean) => void
} {
  const [status, setStatus] = useState<OnlineStatus | null>(null);
  const [networkUp, setNetworkUp] = useState(() =>
    typeof navigator === 'undefined' ? true : navigator.onLine,
  );

  useEffect(() => {
    let cancelled = false;
    const check = () => {
      getOnlineStatus()
        .then((next) => {
          if (!cancelled) setStatus(next);
        })
        .catch(() => {
          if (!cancelled) setStatus((last) => (last ? { ...last, online: false } : null));
        });
    };
    const up = () => {
      setNetworkUp(true);
      check();
    };
    const down = () => setNetworkUp(false);
    check();
    const timer = window.setInterval(check, POLL_MS);
    window.addEventListener('online', up);
    window.addEventListener('offline', down);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      window.removeEventListener('online', up);
      window.removeEventListener('offline', down);
    };
  }, [refresh]);

  const setEnabled = useCallback((enabled: boolean) => {
    // Shown at once; the backend's answer then confirms it.
    setStatus((last) => (last ? { ...last, enabled, online: enabled && last.online } : last));
    setOnlineSwitch(enabled)
      .then(setStatus)
      .catch(() => {
        getOnlineStatus().then(setStatus).catch(() => undefined);
      });
  }, []);

  const state = status && {
    switchable: status.switchable,
    enabled: status.enabled,
    online: (!status.switchable || status.enabled) && status.online && networkUp,
  };
  return { state, setEnabled };
}
