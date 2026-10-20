import { Keyboard, Mic } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import Button from '../../../shared/components/Button';
import { useTranscriber } from '../../voice/useTranscriber';
import Composer from './Composer';
import MicButton from './MicButton';
import styles from './Conversation.module.css';

interface MessageComposerProps {
  onSend: (text: string, mode?: 'text' | 'voice') => void;
  busy?: boolean;
  isEmpty?: boolean;
  profileName?: string;
}

export function MessageComposer({
  onSend,
  busy = false,
  isEmpty = false,
  profileName = 'Learner',
}: MessageComposerProps) {
  const [draft, setDraft] = useState('');
  const [typing, setTyping] = useState(false);
  const fieldRef = useRef<HTMLTextAreaElement>(null);
  const draftRef = useRef(draft);
  draftRef.current = draft;

  const isVoiceTranscript = useRef(false);
  // Text that was already in the box when the current mic session started.
  // New transcript chunks are appended after this prefix so previous phrases are never lost.
  const draftBeforeMic = useRef('');

  // Offline recognition, by Chrome's on-device Web Speech or else the backend's Canary: the live
  // text and the final transcript fill the draft.
  const transcriber = useTranscriber((text) => {
    const prefix = draftBeforeMic.current.trim();
    const next = prefix ? `${prefix} ${text}` : text;
    draftRef.current = next;
    setDraft(next);
  });
  const listening = transcriber.status !== 'idle';

  useEffect(() => {
    if (isEmpty) {
      setTyping(false);
    }
  }, [isEmpty]);

  const focusFieldEnd = () => {
    setTimeout(() => {
      if (fieldRef.current) {
        fieldRef.current.focus();
        fieldRef.current.selectionStart = fieldRef.current.value.length;
        fieldRef.current.selectionEnd = fieldRef.current.value.length;
      }
    }, 50);
  };

  // The capture ends on a second tap, on an error, or when the engine hears the student stop: a
  // pause for the backend, 10 s of silence for Web Speech. Whatever it heard goes into the box so
  // the student can check it before sending.
  const wasListening = useRef(false);
  useEffect(() => {
    if (wasListening.current && !listening) {
      if (draftRef.current.trim()) {
        setTyping(true);
        focusFieldEnd();
      }
    }
    wasListening.current = listening;
  }, [listening]);

  const handleSend = () => {
    const text = draft.trim();
    if (!text || busy) return;
    onSend(text, isVoiceTranscript.current ? 'voice' : 'text');
    setDraft('');
    draftRef.current = '';
    draftBeforeMic.current = '';
    isVoiceTranscript.current = false;
  };

  const handleToggleMic = () => {
    if (busy) return;
    if (transcriber.status === 'idle') {
      // Snapshot whatever is already in the box so the callback can append after it.
      draftBeforeMic.current = draftRef.current;
      isVoiceTranscript.current = true;
      void transcriber.start();
    } else {
      // Stops listening; the final transcript then lands in the box without being sent.
      transcriber.stop();
    }
  };

  const handleCancel = () => {
    transcriber.cancel();
    setDraft('');
    draftRef.current = '';
    draftBeforeMic.current = '';
    isVoiceTranscript.current = false;
  };

  const micCaption =
    transcriber.status === 'starting'
      ? 'Getting the mic ready…'
      : transcriber.status === 'listening'
        ? 'Listening. Tap again when you are done.'
        : transcriber.status === 'stopping'
          ? 'Finishing what you said…'
          : busy
            ? ''
            : transcriber.error || 'Tap to speak';

  const switchLine = (
    <div className={styles.below}>
      <div className={styles.layer}>
        {typing ? (
          <div className={`text-sm ${styles.otherWay}`}>
            <span>Ready to speak?</span>
            <Button
              variant="text"
              icon={<Mic aria-hidden="true" />}
              onClick={() => {
                setTyping(false);
                setDraft('');
                draftRef.current = '';
              }}
            >
              Speak Your Question
            </Button>
          </div>
        ) : (
          <div className={`text-sm ${styles.otherWay}`}>
            <span>Can’t speak right now?</span>
            <Button
              variant="text"
              icon={<Keyboard aria-hidden="true" />}
              onClick={() => {
                setTyping(true);
                setTimeout(() => fieldRef.current?.focus(), 50);
              }}
            >
              Type Your Question
            </Button>
          </div>
        )}
      </div>
    </div>
  );

  if (isEmpty) {
    return (
      <div className={styles.empty}>
        <div className={styles.emptyColumn}>
          <div className={styles.greeting}>
            <div className={styles.layer}>
              {listening && draft.trim() ? (
                <div className={styles.heard}>
                  <div className={styles.heardWords}>{draft}</div>
                </div>
              ) : (
                <>
                  <p className={styles.greetingName}>Hi, {profileName}</p>
                  <h1 className={styles.greetingPrompt}>
                    What do you want to understand today?
                  </h1>
                </>
              )}
            </div>
          </div>

          <div className={styles.ask}>
            <div className={`${styles.layer} ${typing ? styles.away : ''}`}>
              <div className={styles.micBlock}>
                <MicButton
                  size="empty"
                  listening={listening}
                  busy={busy}
                  onClick={handleToggleMic}
                />
                <p className={`caption ${styles.micCaption}`} role="status">
                  {micCaption}
                </p>
              </div>
            </div>
            <div className={`${styles.layer} ${!typing ? styles.away : ''}`}>
              <div className={styles.typeBox}>
                <Composer
                  value={draft}
                  onChange={setDraft}
                  onSend={handleSend}
                  busy={busy}
                  inputRef={fieldRef}
                />
              </div>
            </div>
          </div>

          {listening ? (
            <div className={styles.below}>
              <div className={styles.layer}>
                <Button variant="outline" onClick={handleCancel}>
                  Cancel
                </Button>
              </div>
            </div>
          ) : (
            switchLine
          )}
        </div>
      </div>
    );
  }

  return (
    <div className={styles.dock}>
      <div className={styles.typeDock}>
        <Composer
          value={draft}
          onChange={setDraft}
          onSend={handleSend}
          onSpeak={handleToggleMic}
          listening={listening}
          hint={listening ? 'Listening. Tap the tick when you are done.' : ''}
          busy={busy}
          inputRef={fieldRef}
        />
      </div>
    </div>
  );
}

export default MessageComposer;
