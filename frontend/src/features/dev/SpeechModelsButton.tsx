import { AudioLines, RotateCw } from 'lucide-react';
import { useCallback, useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from 'react';

import { getSystemInfo } from '../../api/endpoints/system';
import { toProblem } from '../../api/http';
import type { SystemInfo } from '../../api/types';
import IconButton from '../../shared/components/IconButton';
import { useModal } from '../../shared/hooks/useModal';
import { latestEngine, subscribeEngine } from '../voice/lastEngine';
import { ON_DEVICE_LANG, onDeviceSpeech, type OnDeviceStatus, type SpeechEngine } from '../voice/onDeviceSpeech';
import styles from './SpeechModelsButton.module.css';

const ENGINES: Record<SpeechEngine, string> = {
  webspeech: 'Web Speech (Chrome, on device)',
  sherpa: 'Sherpa (backend)',
};

const PACK: Record<OnDeviceStatus, string> = {
  available: 'Installed',
  downloadable: 'Not installed',
  downloading: 'Downloading',
  unavailable: 'Unavailable',
  unsupported: 'Not in this browser',
};

type Backend =
  | { state: 'loading' }
  | { state: 'loaded'; info: SystemInfo }
  | { state: 'failed'; detail: string };

/**
 * Development builds only: which speech-to-text and text-to-speech models the app is using, and
 * whether the laptop is online, in a small panel that opens from a button at the top right.
 */
export default function SpeechModelsButton() {
  const [open, setOpen] = useState(false);
  const [backend, setBackend] = useState<Backend>({ state: 'loading' });
  const [pack, setPack] = useState<OnDeviceStatus | null>(null);
  const online = useSyncExternalStore(subscribeOnline, () => navigator.onLine);
  const engine = useSyncExternalStore(subscribeEngine, latestEngine);
  const anchor = useRef<HTMLDivElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const generation = useRef(0);
  const close = useCallback(() => setOpen(false), []);
  useModal(panel, open, close, 'first');

  const refresh = useCallback(() => {
    const current = ++generation.current;
    setBackend({ state: 'loading' });
    setPack(null);
    getSystemInfo().then(
      (info) => {
        if (generation.current === current) setBackend({ state: 'loaded', info });
      },
      (error: unknown) => {
        if (generation.current === current) setBackend({ state: 'failed', detail: toProblem(error).detail });
      },
    );
    void onDeviceSpeech.status().then((status) => {
      if (generation.current === current) setPack(status);
    });
  }, []);

  useEffect(() => {
    if (!open) return;
    refresh();
    const onPointerDown = (event: PointerEvent) => {
      if (!anchor.current?.contains(event.target as Node)) close();
    };
    document.addEventListener('pointerdown', onPointerDown);
    return () => document.removeEventListener('pointerdown', onPointerDown);
  }, [open, refresh, close]);

  const fromBackend = (model: (info: SystemInfo) => string | null | undefined): ReactNode => {
    if (backend.state === 'loading') return 'Loading…';
    if (backend.state === 'failed') return <span className={styles.warn}>{backend.detail}</span>;
    return model(backend.info) ?? <span className={styles.warn}>Not loaded</span>;
  };
  const disabledBy = onDeviceSpeech.disabledBy;

  return (
    <div ref={anchor} className={styles.anchor}>
      <IconButton
        label="Speech models (dev)"
        className={styles.button}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen((isOpen) => !isOpen)}
      >
        <AudioLines aria-hidden="true" />
      </IconButton>
      {open && (
        <div ref={panel} className={styles.panel} role="dialog" aria-label="Speech models">
          <div className={styles.header}>
            <span className="label">Dev · Speech models</span>
            <IconButton label="Refresh" className={styles.refresh} onClick={refresh}>
              <RotateCw aria-hidden="true" />
            </IconButton>
          </div>

          <p className={`text-sm ${styles.network}`}>
            <span className={online ? styles.onlineDot : styles.offlineDot} aria-hidden="true" />
            {online ? 'Online' : 'Offline'}
          </p>

          <section className={styles.section}>
            <h2 className="label">Speech to text</h2>
            <dl className={`text-sm ${styles.rows}`}>
              <Row name="Last dictation" note={engine?.reason}>
                {engine ? ENGINES[engine.engine] : 'None yet'}
              </Row>
              <Row name="Chrome pack" note={disabledBy && `Web Speech is off for this page (${disabledBy})`}>
                {`${ON_DEVICE_LANG} · ${pack ? PACK[pack] : 'Checking…'}`}
              </Row>
              <Row name="Sherpa model">{fromBackend((info) => info.models.stt)}</Row>
            </dl>
          </section>

          <section className={styles.section}>
            <h2 className="label">Text to speech</h2>
            <dl className={`text-sm ${styles.rows}`}>
              <Row name="Piper voice">{fromBackend((info) => info.models.tts_voice)}</Row>
            </dl>
          </section>
        </div>
      )}
    </div>
  );
}

function Row({ name, note, children }: { name: string; note?: string | null; children: ReactNode }) {
  return (
    <>
      <dt>{name}</dt>
      <dd>
        {children}
        {note && <span className={`caption ${styles.note}`}>{note}</span>}
      </dd>
    </>
  );
}

function subscribeOnline(listener: () => void): () => void {
  window.addEventListener('online', listener);
  window.addEventListener('offline', listener);
  return () => {
    window.removeEventListener('online', listener);
    window.removeEventListener('offline', listener);
  };
}
