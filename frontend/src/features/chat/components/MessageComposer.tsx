import { ArrowUp, Keyboard, Mic, X } from 'lucide-react';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import Button from '../../../shared/components/Button';
import Mascot from '../../../shared/components/Mascot';
import { cancelSpeech } from '../../../shared/utils/ttsHelper';
import { useTranscriber } from '../../voice/useTranscriber';
import Composer from './Composer';
import EditField from './EditField';
import MicButton from './MicButton';
import styles from './Conversation.module.css';

interface MessageComposerProps {
  onSend: (text: string, mode?: 'text' | 'voice') => void;
  busy?: boolean;
  isEmpty?: boolean;
  profileName?: string;
  isSpeaking?: boolean;
  onStopSpeaking?: () => void;
  // On an empty chat: the last chat, to go back to it.
  lastChat?: { title: string; onOpen: () => void };
  // The Your turn card is waiting for an answer: the dock steps back (faded) so the card leads.
  // It still works, and hover or focus shows it as normal.
  quiet?: boolean;
  // Over the docked mascot's head: the sentence it is reading, when the student scrolled away from it.
  nowReading?: ReactNode;
}

export function MessageComposer({
  onSend,
  busy = false,
  isEmpty = false,
  profileName = 'Learner',
  isSpeaking = false,
  onStopSpeaking,
  lastChat,
  quiet = false,
  nowReading,
}: MessageComposerProps) {
  const [draft, setDraft] = useState('');
  const [typing, setTyping] = useState(false);
  const [isTypingMode, setIsTypingMode] = useState(false);
  const [isExitingDock, setIsExitingDock] = useState(false);
  const fieldRef = useRef<HTMLTextAreaElement>(null);
  const draftRef = useRef(draft);
  draftRef.current = draft;

  const isVoiceTranscript = useRef(false);
  // Text that was already in the box when the current mic session started.
  // New transcript chunks are appended after this prefix so previous phrases are never lost.
  const draftBeforeMic = useRef('');

  // Offline recognition, by Chrome's on-device Web Speech or else the backend's Canary: the live
  // text and the final transcript fill the draft.
  const transcriber = useTranscriber((chunkText) => {
    const prefix = draftBeforeMic.current.trim();
    const next = prefix ? `${prefix} ${chunkText.trim()}` : chunkText.trim();
    draftRef.current = next;
    setDraft(next);
  });
  const listening = transcriber.status !== 'idle';
  // The Your turn card's mic is listening: this one waits until it is done.
  const micBusy = busy || transcriber.micElsewhere;
  // The card has its own mic for the answer, so this one is for a new question: it sinks and says so.
  const stepBack = quiet && !listening;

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
        if (isEmpty) {
          setTyping(true);
        } else {
          setIsTypingMode(true);
        }
        focusFieldEnd();
      }
    }
    wasListening.current = listening;
  }, [listening, isEmpty]);

  const canSend = !busy && !listening && draft.trim() !== '';

  const handleSend = () => {
    const text = draft.trim();
    if (!text || busy) return;
    onSend(text, isVoiceTranscript.current ? 'voice' : 'text');
    setDraft('');
    draftRef.current = '';
    draftBeforeMic.current = '';
    if (isVoiceTranscript.current) {
      setIsTypingMode(false);
    }
    isVoiceTranscript.current = false;
    setTyping(false);
  };

  const handleStartTyping = (e?: React.SyntheticEvent) => {
    e?.stopPropagation();
    e?.preventDefault();
    isVoiceTranscript.current = false;
    setIsExitingDock(true);
    setTimeout(() => {
      setIsTypingMode(true);
      setIsExitingDock(false);
      focusFieldEnd();
    }, 320);
  };

  const handleStartMic = (e?: React.SyntheticEvent) => {
    e?.stopPropagation();
    e?.preventDefault();
    if (micBusy || transcriber.status !== 'idle') return;

    // Immediately stop/cancel any active or pending TTS speech so mic doesn't pick up speaker output
    onStopSpeaking?.();
    cancelSpeech();
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    if (typeof document !== 'undefined') {
      const audios = document.querySelectorAll('audio');
      audios.forEach((audio) => {
        try {
          audio.pause();
          audio.currentTime = 0;
        } catch {
          // ignore
        }
      });
    }

    // Snapshot existing text so new transcript chunks concatenate without overwriting
    draftBeforeMic.current = draftRef.current.trim();
    isVoiceTranscript.current = true;
    void transcriber.start();
  };

  const handleStopMic = (e?: React.SyntheticEvent) => {
    e?.stopPropagation();
    e?.preventDefault();
    if (transcriber.status === 'listening') {
      transcriber.stop();
    }
  };

  const handleCancelMic = (e?: React.SyntheticEvent) => {
    e?.stopPropagation();
    e?.preventDefault();
    transcriber.cancel();
    setDraft(draftBeforeMic.current);
    draftRef.current = draftBeforeMic.current;
  };

  const micCaption =
    transcriber.status === 'starting'
      ? 'Getting the mic ready…'
      : transcriber.status === 'listening'
        ? 'Listening. Tap the tick when you are done.'
        : transcriber.status === 'stopping'
          ? 'Finishing what you said…'
          : micBusy
            ? ''
            : transcriber.error || (stepBack ? 'Ask something new' : 'Tap to speak');

  if (isEmpty) {
    return (
      <div className={styles.empty}>
        {/* Centered Empty Chat Header */}
        <div className={styles.greeting}>
          <div className={styles.layer}>
            <p className={styles.hello}>Hi, {profileName}</p>
            <h1 className={styles.greetingPrompt}>
              What Do You Want to Understand Today?
            </h1>
            {lastChat && !listening && (
              <p className={`text-sm ${styles.lastTime}`}>
                Last time: “{lastChat.title}”{' '}
                <Button variant="text" onClick={lastChat.onOpen}>
                  Continue
                </Button>
              </p>
            )}
          </div>
        </div>

        {/* What is heard, above the mascot: as every later question is shown. */}
        {listening && draft.trim() && (
          <div className={`${styles.scrim} ${styles.scrimEmpty}`}>
            <div className={styles.heardCard}>
              <p>{draft}</p>
            </div>
          </div>
        )}

        {/* Mascot at bottom */}
        <div className={styles.mascotStage}>
          <Mascot
            tone="purple"
            face={true}
            mood="idle"
            pose={isSpeaking ? 'speaking' : listening ? 'listening' : busy ? 'thinking' : 'none'}
            isSpeaking={isSpeaking}
            className={styles.mascotImg}
          />
        </div>

        {/* On the mascot's body: Voice or Review Form */}
        <div className={[styles.onBody, typing && styles.reviewing].filter(Boolean).join(' ')}>
          <div className={styles.micOnBody}>
            <div className={styles.micBlock}>
              <div className={styles.withCancel}>
                <MicButton
                  size="body"
                  listening={listening}
                  busy={micBusy}
                  onClick={listening ? handleStopMic : handleStartMic}
                />
                {listening && (
                  <button
                    type="button"
                    className={styles.cancelX}
                    onClick={handleCancelMic}
                    aria-label="Cancel"
                  >
                    <X aria-hidden="true" />
                  </button>
                )}
              </div>
              <p className={`caption ${styles.micCaption}`} role="status">
                {micCaption}
              </p>
            </div>
            {!listening && (
              <div className={styles.below}>
                <div className={styles.layer}>
                  <div className={`text-sm ${styles.otherWay}`}>
                    <span>Can’t speak right now?</span>
                    <Button
                      variant="text"
                      icon={<Keyboard aria-hidden="true" />}
                      onClick={(e) => {
                        e?.stopPropagation();
                        e?.preventDefault();
                        isVoiceTranscript.current = false;
                        setTyping(true);
                        focusFieldEnd();
                      }}
                    >
                      Type Your Question
                    </Button>
                  </div>
                </div>
              </div>
            )}
          </div>

          {typing && (
            <form
              className={styles.review}
              onSubmit={(event) => {
                event.preventDefault();
                if (canSend) handleSend();
              }}
            >
              <p className={`body-s ${styles.reviewHint}`} role="status">
                {listening
                  ? 'Listening. Tap the tick when you are done.'
                  : isVoiceTranscript.current
                    ? 'Fix anything I got wrong, then send.'
                    : 'Type your question, then send.'}
              </p>
              <EditField
                value={draft}
                onChange={(val) => {
                  setDraft(val);
                  draftRef.current = val;
                  draftBeforeMic.current = val.trim();
                }}
                onEnter={() => {
                  if (canSend) handleSend();
                }}
                readOnly={listening}
                inputRef={fieldRef}
                label="Your question"
              />
              {listening ? (
                <div className={styles.reviewListening}>
                  <div className={styles.withCancel}>
                    <MicButton
                      size="dock"
                      listening={true}
                      onClick={handleStopMic}
                    />
                    <button
                      type="button"
                      className={styles.cancelX}
                      onClick={handleCancelMic}
                      aria-label="Cancel"
                    >
                      <X aria-hidden="true" />
                    </button>
                  </div>
                </div>
              ) : (
                <div className={styles.reviewActions}>
                  <button
                    type="button"
                    className={styles.onBodyOutline}
                    onClick={(e) => {
                      e.preventDefault();
                      e.stopPropagation();
                      handleStartMic(e);
                    }}
                  >
                    <Mic aria-hidden="true" />
                    Speak Again
                  </button>
                  <button
                    type="submit"
                    className={[styles.onBodySend, canSend && styles.canSend].filter(Boolean).join(' ')}
                    disabled={!canSend}
                  >
                    Send
                    <ArrowUp aria-hidden="true" />
                  </button>
                </div>
              )}
            </form>
          )}
        </div>
      </div>
    );
  }

  // Continuing Chat:
  // State 1: Docked mascot with mic button and "Can't speak right now? Type Your Question"
  if (!isTypingMode || isExitingDock) {
    return (
      <>
        {listening && draft.trim() && (
          <div className={styles.scrim} aria-hidden={!listening}>
            <div className={styles.heardCard}>
              <p>{draft}</p>
            </div>
          </div>
        )}
        <div
          className={[
            styles.dockBody,
            isExitingDock && styles.dockBodyLeaving,
            stepBack && !isExitingDock && styles.quiet,
          ]
            .filter(Boolean)
            .join(' ')}
        >
          <div
            className={[styles.dockMascot, isExitingDock && styles.dockMascotLeaving]
              .filter(Boolean)
              .join(' ')}
          >
            <Mascot
              tone="purple"
              face={true}
              mood="idle"
              pose={isSpeaking ? 'speaking' : listening ? 'listening' : busy ? 'thinking' : 'none'}
              isSpeaking={isSpeaking}
              className={styles.mascotImg}
            />
          </div>
          <div
            className={[styles.dockControls, isExitingDock && styles.dockControlsLeaving]
              .filter(Boolean)
              .join(' ')}
          >
            <div className={styles.micBlock}>
              <div className={styles.withCancel}>
                <MicButton
                  size="dock"
                  listening={listening}
                  busy={micBusy}
                  onClick={listening ? handleStopMic : handleStartMic}
                />
                {listening && (
                  <button
                    type="button"
                    className={styles.cancelX}
                    onClick={handleCancelMic}
                    aria-label="Cancel"
                  >
                    <X aria-hidden="true" />
                  </button>
                )}
              </div>
              <p className={`caption ${styles.micCaption}`} role="status">
                {micCaption}
              </p>
            </div>
            {!listening && (
              <div className={styles.below}>
                <div className={styles.layer}>
                  <div className={`text-sm ${styles.otherWay}`}>
                    <span>Can’t speak right now?</span>
                    <Button
                      variant="text"
                      icon={<Keyboard aria-hidden="true" />}
                      onClick={handleStartTyping}
                    >
                      Type Your Question
                    </Button>
                  </div>
                </div>
              </div>
            )}
          </div>
          {!isExitingDock && nowReading && <div className={styles.readingByDock}>{nowReading}</div>}
        </div>
      </>
    );
  }

  // State 2: Green composer box with small mascot sliding in and peeking over top-left corner.
  // Space below the green container is completely empty.
  return (
    <div className={[styles.dock, stepBack && styles.quiet].filter(Boolean).join(' ')}>
      <div className={styles.voice}>
        <div className={styles.typeBox}>
          <div className={styles.perchMascot}>
            <Mascot
              tone="purple"
              face={true}
              mood="idle"
              pose={isSpeaking ? 'speaking' : listening ? 'listening' : busy ? 'thinking' : 'none'}
              isSpeaking={isSpeaking}
              className={styles.mascotImg}
            />
          </div>
          <Composer
            value={draft}
            onChange={(val) => {
              setDraft(val);
              draftRef.current = val;
              draftBeforeMic.current = val.trim();
            }}
            onSend={handleSend}
            onMic={listening ? handleStopMic : handleStartMic}
            onCancel={handleCancelMic}
            listening={listening}
            hint={listening ? 'Listening. Tap the tick when you are done.' : ''}
            busy={busy}
            micBusy={transcriber.micElsewhere}
            inputRef={fieldRef}
          />
          {nowReading && <div className={styles.readingByPerch}>{nowReading}</div>}
        </div>
      </div>
    </div>
  );
}

export default MessageComposer;
