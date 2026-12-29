import { ArrowLeft, ShieldCheck } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { checkForUpdates, downloadUpdate, getUpdatePreference, setAutomaticUpdates } from '../../../api/endpoints/updates';
import type { UpdateResult } from '../../../api/endpoints/updates';
import Button from '../../../shared/components/Button';
import styles from '../../privacy/Privacy.module.css';

export default function ProfileSettingsPage() {
  const navigate = useNavigate();
  const [enabled, setEnabled] = useState(true);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<'preference' | 'check' | 'download' | null>(null);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    getUpdatePreference().then((value) => {
      if (active) setEnabled(value.automatic_enabled);
    }).catch(() => {
      if (active) setError('Could not load update settings. Try again.');
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, []);

  const changeEnabled = async (next: boolean) => {
    setBusy('preference');
    setError('');
    try {
      const saved = await setAutomaticUpdates(next);
      setEnabled(saved.automatic_enabled);
    } catch {
      setError('Could not save this setting. Try again.');
    } finally {
      setBusy(null);
    }
  };

  const run = async (action: 'check' | 'download') => {
    setBusy(action);
    setError('');
    setMessage('');
    try {
      const result: UpdateResult = action === 'check' ? await checkForUpdates() : await downloadUpdate();
      const readable = result.message || result.status.replaceAll('_', ' ');
      setMessage(result.version ? `${readable} (version ${result.version}).` : `${readable}.`);
    } catch {
      setError('The update check could not complete. MITRA remains available; try again when online.');
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className={styles.page}>
      <section className={`${styles.column} ${styles.wide}`} aria-labelledby="settings-title">
        <Button variant="outline" icon={<ArrowLeft aria-hidden="true" />} className={styles.back} onClick={() => navigate('/chat')}>
          Back to Chat
        </Button>
        <h1 id="settings-title" className={styles.title}>Profile Settings</h1>
        <div className={`${styles.card} ${styles.cardRow}`}>
          <div className={styles.cardText}>
            <h2 className={styles.cardTitle}>Automatic Updates</h2>
            <p>When on, MITRA checks for signed updates and downloads verified packages in the background. Updates never replace your profiles, chats, settings, login token, browser profile, logs, or downloaded models.</p>
            <p>Turning this off stops automatic checks and downloads. You can still check and download an update below. Security verification stays on in either setting.</p>
          </div>
          <label className={styles.actions}>
            <input
              type="checkbox"
              aria-label="Automatic Updates"
              checked={enabled}
              disabled={loading || busy === 'preference'}
              onChange={(event) => void changeEnabled(event.target.checked)}
            />
            {loading ? 'Loading…' : enabled ? 'On' : 'Off'}
          </label>
        </div>
        <div className={styles.card}>
          <h2 className={styles.cardTitle}>Check for an Update</h2>
          <p>Manual checks remain available when automatic updates are off. MITRA verifies the release signature, package size, and SHA-256 before accepting a download.</p>
          <div className={styles.actions}>
            <Button variant="outline" busy={busy === 'check'} disabled={busy !== null} onClick={() => void run('check')}>Check Now</Button>
            <Button busy={busy === 'download'} disabled={busy !== null} onClick={() => void run('download')}>Check and Download</Button>
          </div>
        </div>
        {message && <p role="status">{message}</p>}
        {error && <p className={styles.error} role="alert">{error}</p>}
        <Button variant="text" icon={<ShieldCheck aria-hidden="true" />} onClick={() => navigate('/privacy')}>
          Account &amp; Privacy
        </Button>
      </section>
    </div>
  );
}
