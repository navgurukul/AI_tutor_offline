import { Square } from 'lucide-react';
import { useEffect, useState } from 'react';
import styles from './NowReading.module.css';

interface Props {
  // The phrase being read while it is out of the student's view; null while they can see it, or
  // once the voice has stopped.
  line: string | null;
  onJump: () => void;
  onStop: () => void;
}

// A quick scroll past the words shouldn't flash the bubble.
const SHOW_AFTER_MS = 300;
// Match .leaving in NowReading.module.css.
const LEAVE_MS = 200;

/** A speech bubble from the mascot's head with the phrase it is reading, when the student has
 * scrolled away from it: a tap goes back there, the button stops the voice. */
export default function NowReading({ line, onJump, onStop }: Props) {
  const [shown, setShown] = useState<string | null>(null);
  const [leaving, setLeaving] = useState(false);

  useEffect(() => {
    if (line !== null) {
      if (shown !== null) {
        setLeaving(false);
        setShown(line);
        return;
      }
      const timer = window.setTimeout(() => setShown(line), SHOW_AFTER_MS);
      return () => window.clearTimeout(timer);
    }
    if (shown === null) return;
    setLeaving(true);
    const timer = window.setTimeout(() => {
      setShown(null);
      setLeaving(false);
    }, LEAVE_MS);
    return () => window.clearTimeout(timer);
    // `shown` is what this sets; it is not a reason to run again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [line]);

  if (shown === null) return null;

  return (
    <div className={[styles.bubble, leaving && styles.leaving].filter(Boolean).join(' ')} role="group" aria-label="Now reading">
      <button type="button" className={styles.line} onClick={onJump} title="Go to where I'm reading">
        <span className={styles.wave} aria-hidden="true">
          <i />
          <i />
          <i />
        </span>
        {/* Keyed by the phrase, so each new one slides in as the voice reaches it. */}
        <span key={shown} className={styles.text}>{shown}</span>
        <span className="visually-hidden">, go to where I'm reading</span>
      </button>
      <button type="button" className={styles.toggle} onClick={onStop} aria-label="Stop reading">
        <Square aria-hidden="true" />
      </button>
    </div>
  );
}
