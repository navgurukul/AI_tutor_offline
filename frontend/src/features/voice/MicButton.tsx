import { Check, Mic } from 'lucide-react';
import type { ButtonHTMLAttributes } from 'react';

import styles from '@/styles/voice.module.css';

import { voiceMessages } from './messages';

interface MicButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** The big mic on the empty chat, or the smaller one docked under the messages. */
  size?: 'empty' | 'docked';
  listening: boolean;
  /**
   * Off while the mic gets ready or an answer is on its way. Unlike `disabled`, the mic keeps
   * keyboard focus, so Space works again the moment it can.
   */
  busy?: boolean;
}

/** Tap once to listen, tap again to send. */
export function MicButton({
  size = 'docked',
  listening,
  busy = false,
  className,
  onClick,
  ...props
}: MicButtonProps) {
  const classes = [
    styles.mic,
    size === 'empty' && styles.micEmpty,
    listening && styles.micListening,
    className,
  ]
    .filter(Boolean)
    .join(' ');
  return (
    <button
      type="button"
      className={classes}
      aria-label={listening ? voiceMessages.mic.send : voiceMessages.mic.speak}
      aria-pressed={listening}
      aria-disabled={busy || undefined}
      onClick={busy ? undefined : onClick}
      {...props}
    >
      {listening && (
        <>
          <span className={styles.ring} aria-hidden="true" />
          <span className={styles.ring} aria-hidden="true" />
        </>
      )}
      {listening ? <Check aria-hidden="true" /> : <Mic aria-hidden="true" />}
    </button>
  );
}
