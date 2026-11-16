import { useEffect, useState } from 'react';
import { getOnline } from '../../api/endpoints/online';

// How often the status is asked again while nothing happens.
const POLL_MS = 15_000;

/**
 * Online when the browser has a network and the backend says the online model will answer the
 * next question: it is set up, and not paused after a failure. Null until the first answer.
 * Asked again every 15 s, when the network comes or goes, and whenever `refresh` changes (after
 * each answer, so a fallback to the laptop's model shows at once).
 */
export function useOnline(refresh: unknown): boolean | null {
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);
  const [networkUp, setNetworkUp] = useState(() =>
    typeof navigator === 'undefined' ? true : navigator.onLine,
  );

  useEffect(() => {
    let cancelled = false;
    const check = () => {
      getOnline()
        .then((online) => {
          if (!cancelled) setBackendOnline(online);
        })
        .catch(() => {
          if (!cancelled) setBackendOnline(false);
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

  if (!networkUp) return false;
  return backendOnline;
}
