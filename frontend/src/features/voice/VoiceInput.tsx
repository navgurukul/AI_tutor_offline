import { useState, type ReactNode } from 'react';

import { Button } from '@/shared/components/Button';
import styles from '@/styles/voice.module.css';

import { voiceMessages } from './messages';
import { MicButton } from './MicButton';
import { useTranscriber, type TranscriberStatus } from './useTranscriber';

interface VoiceInputProps {
  size: 'empty' | 'docked';
  /** True while an answer is on its way: the mic waits until it lands. */
  busy: boolean;
  /** Sends what the student said. */
  onSend: (question: string) => void;
  /** Under the mic when it isn't listening, such as the way over to typing. */
  below: ReactNode;
}

/** The mic, what it has heard so far, and a line saying what it's doing. */
export function VoiceInput({ size, busy, onSend, below }: VoiceInputProps) {
  const [heard, setHeard] = useState('');
  // After a send with nothing heard, until the next try.
  const [missed, setMissed] = useState(false);

  const transcriber = useTranscriber({
    onPartial: setHeard,
    onFinal(text) {
      setHeard('');
      const question = text.trim();
      if (question) onSend(question);
      else setMissed(true);
    },
  });
  const { status, error } = transcriber;
  const active = status !== 'idle';

  function tapMic() {
    if (status === 'listening') {
      transcriber.stop();
    } else {
      setHeard('');
      setMissed(false);
      void transcriber.start();
    }
  }

  function cancel() {
    transcriber.cancel();
    setHeard('');
  }

  return (
    <div className={size === 'empty' ? `${styles.voice} ${styles.voiceEmpty}` : styles.voice}>
      {heard && (
        <div className={`text-lg weight-medium ${styles.heard}`}>
          <div className={styles.heardWords}>
            <p>{heard}</p>
          </div>
        </div>
      )}
      <MicButton
        size={size}
        listening={status === 'listening'}
        busy={busy || status === 'starting' || status === 'stopping'}
        onClick={tapMic}
      />
      {error && !active ? (
        <p className={`caption ${styles.error}`} role="alert">
          {error}
        </p>
      ) : (
        <p className={`caption ${styles.caption}`} role="status">
          {captionFor(status, missed, busy)}
        </p>
      )}
      <div className={styles.below}>
        {status === 'starting' || status === 'listening' ? (
          <Button variant="ghost" onClick={cancel}>
            {voiceMessages.cancel}
          </Button>
        ) : (
          below
        )}
      </div>
    </div>
  );
}

function captionFor(status: TranscriberStatus, missed: boolean, busy: boolean): string {
  const { caption } = voiceMessages;
  switch (status) {
    case 'starting':
      return caption.starting;
    case 'listening':
      return caption.listening;
    case 'stopping':
      return caption.finishing;
    case 'idle':
      // Nothing while an answer is on its way: the mic is off until it lands.
      if (busy) return '';
      return missed ? caption.missed : caption.ready;
  }
}
