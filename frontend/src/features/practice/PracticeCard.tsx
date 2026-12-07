import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import type { PracticeHint, PracticeResult } from '../../api/types';
import Button from '../../shared/components/Button';
import { Chip } from '../../shared/components/Chip';
import MicButton from '../chat/components/MicButton';
import { useTranscriber } from '../voice/useTranscriber';
import { placeIn } from './learnText';
import styles from './Practice.module.css';

type Props = {
  question: string;
  // Marks the reply. Rejects when the backend cannot be reached: the tutor explains instead.
  onAnswer: (reply: string) => Promise<PracticeResult>;
  // No answer to compare with (offline, or no checked key): the tutor explains it in a turn.
  onExplain: (reply: string, attemptId: string | null) => void;
  onSelfCheck: (attemptId: string, gotIt: boolean) => void;
  // A hint that is right: the checked answer key's, or a sentence of the book.
  onHint: () => Promise<PracticeHint>;
  // Opens My practice.
  onProgress?: () => void;
  // Stops an answer being read aloud before the mic listens.
  onStopSpeaking?: () => void;
  // Whether the card is waiting for an answer: meanwhile the dock below steps back.
  onWaiting?: (waiting: boolean) => void;
  busy?: boolean;
};

type Stage =
  | { kind: 'answering' }
  | { kind: 'checking'; reply: string }
  | { kind: 'compare'; reply: string; answer: string; attemptId: string | null }
  | { kind: 'checked'; reply: string; answer: string; gotIt: boolean }
  | { kind: 'explaining'; reply: string }
  | { kind: 'skipped' };

// Your turn: the student answers the practice question the answer ended with. It never says
// right or wrong: the student sees the right answer and says themselves whether they had it.
export default function PracticeCard({
  question,
  onAnswer,
  onExplain,
  onSelfCheck,
  onHint,
  onProgress,
  onStopSpeaking,
  onWaiting,
  busy = false,
}: Props) {
  const [stage, setStage] = useState<Stage>({ kind: 'answering' });
  const [reply, setReply] = useState('');
  const [hint, setHint] = useState<{ text: string; place: string } | 'none' | 'loading' | null>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const mic = useRef<HTMLButtonElement>(null);

  // The answer can be said: what is heard goes into the box after any words already there, and
  // the student checks it before Submit answer, since science words are sometimes misheard.
  const replyBeforeMic = useRef('');
  const transcriber = useTranscriber((heard) => {
    const before = replyBeforeMic.current;
    setReply(before ? `${before} ${heard.trim()}` : heard.trim());
  });
  const listening = transcriber.status !== 'idle';
  const micBusy = busy || transcriber.micElsewhere;

  const toggleMic = () => {
    if (transcriber.status === 'starting' || transcriber.status === 'listening') {
      transcriber.stop();
      return;
    }
    if (listening || micBusy) return;
    onStopSpeaking?.();
    replyBeforeMic.current = reply.trim();
    void transcriber.start();
  };

  // Once the mic stops, the box has the focus, so the student can fix a word and press Enter.
  const wasListening = useRef(false);
  useEffect(() => {
    const box = field.current;
    if (wasListening.current && !listening && box?.value.trim()) {
      box.focus({ preventScroll: true });
      box.setSelectionRange(box.value.length, box.value.length);
    }
    wasListening.current = listening;
  }, [listening]);

  const waiting = stage.kind === 'answering';
  useEffect(() => {
    onWaiting?.(waiting);
    return () => onWaiting?.(false);
  }, [onWaiting, waiting]);

  // The card takes the focus from where the question was asked: the answer box after a typed
  // question (focus is still in the empty box it was sent from), the mic after a spoken one
  // (nothing has focus once it is sent). Focus anywhere else, or in a box with words in it, stays.
  useEffect(() => {
    const active = document.activeElement;
    if (active instanceof HTMLTextAreaElement && !active.value.trim()) {
      field.current?.focus({ preventScroll: true });
    } else if (!active || active === document.body) {
      mic.current?.focus({ preventScroll: true });
    }
  }, []);

  const showHint = async () => {
    setHint('loading');
    try {
      const found = await onHint();
      setHint(found.hint ? { text: found.hint, place: placeIn(found.source) } : 'none');
    } catch {
      setHint('none');
    }
  };
  const card = useRef<HTMLDivElement>(null);
  const fieldId = useId();

  // Also as the mic's line comes and goes, so the buttons under it stay in view.
  useEffect(() => {
    card.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
  }, [stage.kind, transcriber.status, transcriber.error]);

  if (stage.kind === 'skipped') return null;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const text = reply.trim();
    if (!text || busy || listening) return;
    setStage({ kind: 'checking', reply: text });
    try {
      const result = await onAnswer(text);
      if (result.answer) {
        setStage({ kind: 'compare', reply: text, answer: result.answer, attemptId: result.attempt_id });
      } else {
        setStage({ kind: 'explaining', reply: text });
        onExplain(text, result.attempt_id);
      }
    } catch {
      setStage({ kind: 'explaining', reply: text });
      onExplain(text, null);
    }
  };

  const yours = (text: string) => (
    <p className={`text-sm ${styles.yours}`}>
      <span className={styles.yoursLabel}>Your answer:</span> {text}
    </p>
  );

  const micLine =
    transcriber.status === 'starting'
      ? 'Getting the mic ready…'
      : transcriber.status === 'listening'
        ? 'Listening. Tap the tick when you are done.'
        : transcriber.status === 'stopping'
          ? 'Finishing what you said…'
          : transcriber.error;

  return (
    <div
      className={[styles.card, waiting && styles.waiting].filter(Boolean).join(' ')}
      ref={card}
      role="group"
      aria-label="Your turn"
      data-inspect="PracticeCard"
    >
      <p className={`label ${styles.cardTitle}`}>🎯 Your turn</p>
      <p className="text weight-medium">{question}</p>

      {stage.kind === 'answering' && (
        <form className={styles.answerForm} onSubmit={(event) => void submit(event)}>
          <label htmlFor={fieldId} className="visually-hidden">
            Your answer
          </label>
          <div className={styles.answerBox}>
            <textarea
              id={fieldId}
              ref={field}
              className={styles.answerField}
              value={reply}
              rows={2}
              maxLength={1000}
              placeholder="Type or say your answer"
              readOnly={listening}
              onChange={(event) => setReply(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && !event.shiftKey) {
                  event.preventDefault();
                  void submit(event);
                }
              }}
            />
            <MicButton
              ref={mic}
              size="inline"
              className={styles.cardMic}
              listening={listening}
              busy={micBusy}
              aria-label={listening ? 'Stop listening' : 'Say your answer'}
              onClick={toggleMic}
            />
          </div>
          {micLine && (
            <p className={`text-sm ${styles.status}`} role="status">
              {micLine}
            </p>
          )}
          <div className={styles.row}>
            <Button type="submit" disabled={!reply.trim() || busy || listening}>
              Submit answer
            </Button>
            <Chip onClick={() => void showHint()} disabled={busy || hint !== null}>
              💡 Hint
            </Chip>
            <Button
              variant="text"
              onClick={() => {
                transcriber.cancel();
                setStage({ kind: 'skipped' });
              }}
            >
              Skip
            </Button>
          </div>
        </form>
      )}

      {stage.kind === 'answering' && hint === 'loading' && (
        <p className={`text-sm ${styles.status}`} role="status">
          Finding a hint…
        </p>
      )}
      {stage.kind === 'answering' && hint === 'none' && (
        <p className={`text-sm ${styles.status}`} role="status">
          No hint for this one. Try your best answer: you will see the right one after.
        </p>
      )}
      {stage.kind === 'answering' && hint && typeof hint === 'object' && (
        <p className={`text-sm ${styles.hintLine}`} role="status">
          <span className={styles.yoursLabel}>💡 Hint:</span> {hint.text}
          {hint.place && <span className={styles.place}> (from your book: {hint.place})</span>}
        </p>
      )}

      {stage.kind === 'checking' && (
        <>
          {yours(stage.reply)}
          <p className={`text-sm ${styles.status}`} role="status">
            Looking at your answer…
          </p>
        </>
      )}

      {stage.kind === 'compare' && (
        <>
          {yours(stage.reply)}
          <p className={`text-sm ${styles.status}`} role="status">
            Here is the answer. Compare it with yours:
          </p>
          <p className={`text ${styles.modelAnswer}`}>{stage.answer}</p>
          <div className={styles.row} role="group" aria-label="Did you have it?">
            <Chip
              className={styles.primaryChip}
              onClick={() => {
                if (stage.attemptId) onSelfCheck(stage.attemptId, true);
                setStage({ kind: 'checked', reply: stage.reply, answer: stage.answer, gotIt: true });
              }}
            >
              👍 I had it
            </Chip>
            <Chip
              onClick={() => {
                if (stage.attemptId) onSelfCheck(stage.attemptId, false);
                setStage({ kind: 'checked', reply: stage.reply, answer: stage.answer, gotIt: false });
              }}
            >
              🤔 I missed something
            </Chip>
          </div>
        </>
      )}

      {stage.kind === 'checked' && (
        <>
          {yours(stage.reply)}
          <p className={`text ${styles.modelAnswer}`}>{stage.answer}</p>
          <p className={`text-sm ${styles.status}`} role="status">
            {stage.gotIt
              ? '🌟 Great work! It is saved in My practice.'
              : 'Saved in My practice to revise. Tap “Explain another way” to see it differently.'}
          </p>
          {onProgress && (
            <Button variant="text" onClick={onProgress}>
              📈 See my practice
            </Button>
          )}
        </>
      )}

      {stage.kind === 'explaining' && (
        <>
          {yours(stage.reply)}
          <p className={`text-sm ${styles.status}`} role="status">
            Your answer is saved. The tutor is writing the right answer below: compare it
            with yours.
          </p>
        </>
      )}
    </div>
  );
}
