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
  const [typing, setTyping] = useState(!isEmpty);
  const [listening, setListening] = useState(false);
  const fieldRef = useRef<HTMLTextAreaElement>(null);
  const draftRef = useRef(draft);
  draftRef.current = draft;

  const isVoiceTranscript = useRef(false);
  const recognitionRef = useRef<any>(null);

  // Hook into offline STT transcriber
  const transcriber = useTranscriber((text) => {
    isVoiceTranscript.current = true;
    draftRef.current = text;
    setDraft(text);
  });

  useEffect(() => {
    if (isEmpty) {
      setTyping(false);
    }
  }, [isEmpty]);

  const handleSend = () => {
    const text = draft.trim();
    if (!text || busy) return;
    onSend(text, isVoiceTranscript.current ? 'voice' : 'text');
    setDraft('');
    draftRef.current = '';
    isVoiceTranscript.current = false;
  };

  const startListening = () => {
    setListening(true);
    setDraft('');
    draftRef.current = '';
    isVoiceTranscript.current = true;

    // Start offline STT transcriber
    void transcriber.start();

    // Also support Web Speech API fallback for browser environment
    const SpeechRecognition =
      (window as unknown as { SpeechRecognition?: any; webkitSpeechRecognition?: any }).SpeechRecognition ||
      (window as unknown as { SpeechRecognition?: any; webkitSpeechRecognition?: any }).webkitSpeechRecognition;

    if (SpeechRecognition) {
      try {
        const recognition = new SpeechRecognition();
        recognition.lang = 'en-IN';
        recognition.interimResults = true;
        recognition.continuous = true;
        recognition.onresult = (event: any) => {
          const transcript = Array.from(event.results)
            .map((r: any) => r[0].transcript)
            .join('');
          draftRef.current = transcript;
          setDraft(transcript);
        };
        recognition.onerror = () => {
          // ignore error
        };
        recognition.onend = () => {
          // ended
        };
        recognition.start();
        recognitionRef.current = recognition;
      } catch {
        // fallback
      }
    }
  };

  const stopListening = (shouldSwitchToType = true) => {
    setListening(false);
    try {
      transcriber.stop();
    } catch {
      // ignore
    }
    if (recognitionRef.current) {
      try {
        recognitionRef.current.stop();
      } catch {
        // ignore
      }
      recognitionRef.current = null;
    }

    const currentText = draftRef.current.trim();
    if (shouldSwitchToType && currentText) {
      setTyping(true);
      setTimeout(() => {
        if (fieldRef.current) {
          fieldRef.current.focus();
          fieldRef.current.selectionStart = fieldRef.current.value.length;
          fieldRef.current.selectionEnd = fieldRef.current.value.length;
        }
      }, 50);
    }
  };

  const handleToggleMic = () => {
    if (busy) return;
    if (!listening) {
      startListening();
    } else {
      // Tapping again when done stops listening and switches to text editing without sending
      stopListening(true);
    }
  };

  const handleCancel = () => {
    setDraft('');
    draftRef.current = '';
    stopListening(false);
  };

  const micCaption = listening
    ? 'Listening. Tap again when you are done.'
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
          {listening ? (
            <div className={styles.greeting}>
              <div className={styles.layer}>
                {draft.trim() ? (
                  <div className={styles.heard}>
                    <div className={styles.heardWords}>{draft}</div>
                  </div>
                ) : null}
              </div>
            </div>
          ) : (
            <div className={styles.greeting}>
              <div className={styles.layer}>
                <p className={styles.greetingName}>Hi, {profileName}</p>
                <h1 className={styles.greetingPrompt}>
                  What do you want to understand today?
                </h1>
              </div>
            </div>
          )}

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
      {typing ? (
        <div className={styles.typeDock}>
          <Composer
            value={draft}
            onChange={setDraft}
            onSend={handleSend}
            onSpeak={() => {
              setTyping(false);
              setDraft('');
              draftRef.current = '';
            }}
            busy={busy}
            inputRef={fieldRef}
          />
          {switchLine}
        </div>
      ) : (
        <div className={styles.voice}>
          {listening && draft.trim() ? (
            <div className={styles.heard}>
              <div className={styles.heardWords}>{draft}</div>
            </div>
          ) : null}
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
          {listening ? (
            <Button variant="outline" onClick={handleCancel}>
              Cancel
            </Button>
          ) : (
            switchLine
          )}
        </div>
      )}
    </div>
  );
}

export default MessageComposer;
