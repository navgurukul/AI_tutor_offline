import { useCallback, useEffect, useRef, useState } from 'react';
import { applyUpdate, getUpdateStatus } from '../../../api/endpoints/updates';
import StatusBanner from '../../../shared/components/StatusBanner';
import styles from './UpdateBanner.module.css';

// The updater may finish a download while the picker is open, so it asks again now and then.
export const UPDATE_POLL_MS = 60_000;
// A restart takes about a minute and closes this window. A window still open and answered after
// this long missed it: it shows the status again (ready brings Update now back).
export const RESTART_WAIT_MS = 120_000;

/** "A new version of MITRA is ready", with Update now (#149). Only the profile picker shows it,
 *  so it never appears inside a lesson. Nothing at all unless the update is ready. */
export default function UpdateBanner() {
  const [phase, setPhase] = useState<'none' | 'ready' | 'restarting'>('none');
  const restartingSince = useRef<number | null>(null);

  const refresh = useCallback(async () => {
    try {
      const status = await getUpdateStatus();
      const since = restartingSince.current;
      if (since !== null && Date.now() - since < RESTART_WAIT_MS) return;
      restartingSince.current = null;
      setPhase(status.state === 'ready' ? 'ready' : 'none');
    } catch {
      // The backend is busy or starting: keep what is shown, and ask again later.
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), UPDATE_POLL_MS);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const updateNow = async () => {
    setPhase('restarting');
    restartingSince.current = Date.now();
    try {
      await applyUpdate();
    } catch {
      // Not ready any more, or the request failed: show whatever the status now says.
      restartingSince.current = null;
      setPhase('none');
      void refresh();
    }
  };

  if (phase === 'none') return null;
  return (
    <div className={styles.spot} data-inspect="UpdateBanner">
      {phase === 'ready' ? (
        <StatusBanner tone="info" action={{ label: 'Update now', onClick: () => void updateNow() }}>
          A new version of MITRA is ready
        </StatusBanner>
      ) : (
        <StatusBanner tone="info">MITRA is restarting with the new version. This takes about a minute.</StatusBanner>
      )}
    </div>
  );
}
