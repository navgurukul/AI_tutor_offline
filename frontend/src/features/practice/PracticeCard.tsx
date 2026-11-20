import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import type { PracticeHint, PracticeResult } from '../../api/types';
import Button from '../../shared/components/Button';
import { Chip } from '../../shared/components/Chip';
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
  busy?: boolean;
};

type Stage =
  | { kind: 'answering' }
  | { kind: 'checking'; reply: string }
  | { kind: 'right'; reply: string; answer: string | null }
  | { kind: 'compare'; reply: string; answer: string; attemptId: string | null }
  | { kind: 'checked'; reply: string; answer: string; gotIt: boolean }
  | { kind: 'explaining'; reply: string }
  | { kind: 'skipped' };

// Your turn: the student answers the practice question the answer ended with. It never says
// wrong: "right" only when the backend proved it, and otherwise the student sees the right
// answer and says themselves whether they had it.
export default function PracticeCard({
  question,
  onAnswer,
  onExplain,
  onSelfCheck,
  onHint,
  onProgress,
  busy = false,
}: Props) {
  const [stage, setStage] = useState<Stage>({ kind: 'answering' });
  const [reply, setReply] = useState('');
  const [hint, setHint] = useState<{ text: string; place: string } | 'none' | 'loading' | null>(null);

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

  useEffect(() => {
    card.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
  }, [stage.kind]);

  if (stage.kind === 'skipped') return null;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const text = reply.trim();
    if (!text || busy) return;
    setStage({ kind: 'checking', reply: text });
    try {
      const result = await onAnswer(text);
      if (result.right) setStage({ kind: 'right', reply: text, answer: result.answer });
      else if (result.answer) {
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

  return (
    <div className={styles.card} ref={card} role="group" aria-label="Your turn" data-inspect="PracticeCard">
      <p className={`label ${styles.cardTitle}`}>🎯 Your turn</p>
      <p className="text weight-medium">{question}</p>

      {stage.kind === 'answering' && (
        <form className={styles.answerForm} onSubmit={(event) => void submit(event)}>
          <label htmlFor={fieldId} className="visually-hidden">
            Your answer
          </label>
          <textarea
            id={fieldId}
            className={styles.answerField}
            value={reply}
            rows={2}
            maxLength={1000}
            placeholder="Type your answer"
            onChange={(event) => setReply(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault();
                void submit(event);
              }
            }}
          />
          <div className={styles.row}>
            <Button type="submit" disabled={!reply.trim() || busy}>
              Submit answer
            </Button>
            <Chip onClick={() => void showHint()} disabled={busy || hint !== null}>
              💡 Hint
            </Chip>
            <Button variant="text" onClick={() => setStage({ kind: 'skipped' })}>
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

      {stage.kind === 'right' && (
        <>
          {yours(stage.reply)}
          <p className={`text ${styles.rightLine}`} role="status">
            ✅ Yes, that’s right!
          </p>
          {stage.answer && <p className={`text ${styles.modelAnswer}`}>{stage.answer}</p>}
          {onProgress && (
            <Button variant="text" onClick={onProgress}>
              📈 See my practice
            </Button>
          )}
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
