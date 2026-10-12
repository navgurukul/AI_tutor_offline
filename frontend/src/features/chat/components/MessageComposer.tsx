import { Keyboard, Mic } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import Button from '../../../shared/components/Button';
import Composer from './Composer';
import MicButton from './MicButton';
import styles from './Conversation.module.css';

interface MessageComposerProps {
  onSend: (text: string) => void;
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
  const [typing, setTyping] = useState(!isEmpty);
  const [listening, setListening] = useState(false);
  const fieldRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (isEmpty) {
      setTyping(false);
    }
  }, [isEmpty]);

  const handleSend = () => {
    const text = draft.trim();
    if (!text || busy) return;
    onSend(text);
    setDraft('');
  };

  const handleToggleMic = () => {
    if (busy) return;
    // Simulated mic listening toggle for browser environment
    if (!listening) {
      setListening(true);
      // If Web Speech API is available:
      const SpeechRecognition =
        (window as unknown as { SpeechRecognition?: any; webkitSpeechRecognition?: any }).SpeechRecognition ||
        (window as unknown as { SpeechRecognition?: any; webkitSpeechRecognition?: any }).webkitSpeechRecognition;

      if (SpeechRecognition) {
        try {
          const recognition = new SpeechRecognition();
          recognition.lang = 'en-IN';
          recognition.interimResults = true;
          recognition.onresult = (event: any) => {
            const transcript = Array.from(event.results)
              .map((r: any) => r[0].transcript)
              .join('');
            setDraft(transcript);
          };
          recognition.onend = () => {
            setListening(false);
          };
          recognition.onerror = () => {
            setListening(false);
          };
          recognition.start();
        } catch {
          setListening(false);
        }
      } else {
        // Fallback timeout
        setTimeout(() => {
          setListening(false);
        }, 3000);
      }
    } else {
      setListening(false);
      if (draft.trim()) {
        handleSend();
      }
    }
  };

  const micCaption = listening
    ? 'Listening. Tap again to send.'
    : busy
      ? ''
      : 'Tap to speak';

  const switchLine = (
    <div className={styles.below}>
      <div className={styles.layer}>
        {typing ? (
          <div className={`text-sm ${styles.otherWay}`}>
            <span>Ready to speak?</span>
            <Button
              variant="text"
              icon={<Mic aria-hidden="true" />}
              onClick={() => setTyping(false)}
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
              <h1 className="heading-xl">Hi, {profileName}</h1>
              {listening && draft.trim() ? (
                <div className={styles.heard}>
                  <div className={styles.heardWords}>{draft}</div>
                </div>
              ) : (
                <p className={`title-lg ${styles.hello}`}>
                  What do you want to understand today?
                </p>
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

          {switchLine}
        </div>
      </div>
    );
  }

  return (
    <div className={styles.dock}>
      {typing ? (
        <div className={styles.typeDock}>
          <Composer
            value={draft}
            onChange={setDraft}
            onSend={handleSend}
            onSpeak={() => setTyping(false)}
            busy={busy}
            inputRef={fieldRef}
          />
          {switchLine}
        </div>
      ) : (
        <div className={styles.voice}>
          <div className={styles.micBlock}>
            <MicButton
              size="docked"
              listening={listening}
              busy={busy}
              onClick={handleToggleMic}
            />
            <p className={`caption ${styles.micCaption}`} role="status">
              {micCaption}
            </p>
          </div>
          {switchLine}
        </div>
      )}
    </div>
  );
}

export default MessageComposer;
