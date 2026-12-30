import { ChevronDown, ChevronUp } from 'lucide-react';
import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import type { PracticeHint, PracticeResult } from '../../api/types';
import Button from '../../shared/components/Button';
import { Chip } from '../../shared/components/Chip';
import MarkdownRenderer from '../../shared/components/MarkdownRenderer';
import { containsLatexMath, formatLatexToUnicode } from '../../shared/utils/formatLatexToUnicode';
import type { ChatSource } from '../chat/chatTypes';
import MicButton from '../chat/components/MicButton';
import NotFromBooksLine from '../chat/components/NotFromBooksLine';
import SourceLine from '../chat/components/SourceLine';
import { useTranscriber } from '../voice/useTranscriber';
import { placeIn } from './learnText';
import styles from './Practice.module.css';

export interface PracticeExplanation {
  reply?: string;
  text: string;
  source?: ChatSource;
  // As ChatMessage.notFromBooks: said in place of the book line.
  notFromBooks?: boolean;
  streaming: boolean;
  speaking?: boolean;
  spokenWord?: number;
  attemptId?: string | null;
  selfCheck?: 'got_it' | 'missed' | null;
}

export type CollapseSignal = number | { seq: number; exceptId?: string };

type Props = {
  question: string;
  // Marks the reply. Rejects when the backend cannot be reached: the tutor explains instead.
  onAnswer: (reply: string) => Promise<PracticeResult>;
  // No answer to compare with (offline, or no checked key): the tutor explains inline inside the card.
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
  // Increments to fold the card away, keeping what was written. When `exceptId` matches
  // `cardId`, this card stays open (used when submitting an answer to this card).
  collapseSignal?: CollapseSignal;
  cardId?: string;
  // Inline explanation & self-check state linked to this turn (live or loaded from history).
  explanation?: PracticeExplanation;
  // True when this card belongs to the latest turn (starts expanded; auto-collapses once superseded).
  isActiveTurn?: boolean;
  offline?: boolean;
  busy?: boolean;
};

type Stage =
  | { kind: 'answering' }
  | { kind: 'checking'; reply: string }
  | { kind: 'compare'; reply: string; answer: string; attemptId: string | null }
  | { kind: 'checked'; reply: string; answer: string; gotIt: boolean; attemptId: string | null }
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
  collapseSignal = 0,
  cardId,
  explanation,
  isActiveTurn = true,
  offline = false,
  busy = false,
}: Props) {
  const [stage, setStage] = useState<Stage>({ kind: 'answering' });
  const [isExpanded, setIsExpanded] = useState(isActiveTurn);
  const [reply, setReply] = useState('');
  const [hint, setHint] = useState<{ text: string; place: string } | 'none' | 'loading' | null>(null);
  const [inlineAttemptId, setInlineAttemptId] = useState<string | null>(null);
  const [inlineSelfCheck, setInlineSelfCheck] = useState<'got_it' | 'missed' | null>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const pendingCaret = useRef<number | null>(null);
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

  const hasExplanation = Boolean(explanation);
  // Any open card still waiting for its answer, an earlier turn's too, once it is opened again.
  const waiting = isExpanded && stage.kind === 'answering' && !hasExplanation;
  const onWaitingRef = useRef(onWaiting);
  onWaitingRef.current = onWaiting;
  useEffect(() => {
    onWaitingRef.current?.(waiting);
    return () => onWaitingRef.current?.(false);
  }, [waiting]);

  // The card takes the focus from where the question was asked: the answer box after a typed
  // question (focus is still in the empty box it was sent from), the mic after a spoken one
  // (nothing has focus once it is sent). Focus anywhere else, or in a box with words in it, stays.
  useEffect(() => {
    if (!isActiveTurn || hasExplanation || stage.kind !== 'answering') return;
    const active = document.activeElement;
    if (active instanceof HTMLTextAreaElement && !active.value.trim()) {
      field.current?.focus({ preventScroll: true });
    } else if (!active || active === document.body) {
      mic.current?.focus({ preventScroll: true });
    }
  }, [isActiveTurn, hasExplanation, stage.kind]);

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
  const prevActiveTurnRef = useRef(isActiveTurn);
  const prevStageKindRef = useRef(stage.kind);
  const prevMicRef = useRef(`${transcriber.status}:${transcriber.error ?? ''}`);
  const hasScrolledOnMountRef = useRef(false);

  const [explainSettled, setExplainSettled] = useState(false);
  const wasBusyInExplainRef = useRef(false);
  useEffect(() => {
    if (stage.kind !== 'explaining') {
      wasBusyInExplainRef.current = false;
      setExplainSettled(false);
      return;
    }
    if (busy) {
      wasBusyInExplainRef.current = true;
      setExplainSettled(false);
    } else if (wasBusyInExplainRef.current) {
      setExplainSettled(true);
    }
  }, [stage.kind, busy]);

  const isWriting = explanation
    ? explanation.streaming
    : stage.kind === 'explaining' && (busy || !explainSettled);
  const explanationPending = stage.kind === 'checking' || (stage.kind === 'explaining' && isWriting);

  useEffect(() => {
    if (prevActiveTurnRef.current && !isActiveTurn) {
      transcriber.cancel();
      if (!explanationPending) {
        setIsExpanded(false);
      }
    } else if (!prevActiveTurnRef.current && isActiveTurn) {
      setIsExpanded(true);
    }
    prevActiveTurnRef.current = isActiveTurn;
  }, [isActiveTurn, transcriber, explanationPending]);

  const collapseSeq = typeof collapseSignal === 'number' ? collapseSignal : collapseSignal.seq;
  const collapseExcept = typeof collapseSignal === 'number' ? undefined : collapseSignal.exceptId;
  const prevCollapseRef = useRef(collapseSeq);
  useEffect(() => {
    if (collapseSeq === prevCollapseRef.current) return;
    prevCollapseRef.current = collapseSeq;
    if (collapseExcept && collapseExcept === cardId) return;
    setIsExpanded(false);
  }, [collapseSeq, collapseExcept, cardId]);

  // Bring a newly mounted active-turn card into view once (e.g. after a long answer finishes).
  useEffect(() => {
    if (hasScrolledOnMountRef.current) return;
    hasScrolledOnMountRef.current = true;
    if (!waiting) return;
    card.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
  }, [waiting]);

  // Scroll when submitting/checking an answer or as the mic's line comes and goes while expanded.
  useEffect(() => {
    const prevStage = prevStageKindRef.current;
    prevStageKindRef.current = stage.kind;
    const micKey = `${transcriber.status}:${transcriber.error ?? ''}`;
    const prevMic = prevMicRef.current;
    prevMicRef.current = micKey;

    const stageUpdated =
      prevStage !== stage.kind &&
      (stage.kind === 'checking' ||
        stage.kind === 'compare' ||
        stage.kind === 'checked' ||
        stage.kind === 'explaining');
    const micUpdated = isExpanded && prevMic !== micKey;

    if (stageUpdated || micUpdated) {
      card.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
    }
  }, [stage.kind, transcriber.status, transcriber.error, isExpanded]);

  useEffect(() => {
    if (pendingCaret.current === null || !field.current) return;
    const caret = pendingCaret.current;
    pendingCaret.current = null;
    field.current.setSelectionRange?.(caret, caret);
  }, [reply]);

  const statusLabel =
    stage.kind === 'skipped'
      ? 'Skipped'
      : stage.kind === 'compare' || stage.kind === 'checked' || stage.kind === 'explaining' || hasExplanation
        ? 'Answered'
        : null;

  const resolvedAttemptId = inlineAttemptId ?? explanation?.attemptId ?? null;
  const resolvedSelfCheck = inlineSelfCheck ?? explanation?.selfCheck ?? null;
  const submittedReply = 'reply' in stage ? stage.reply : (explanation?.reply ?? '');

  if (!isExpanded) {
    return (
      <button
        type="button"
        className={styles.collapsedCard}
        aria-expanded={false}
        onClick={() => {
          if (stage.kind === 'skipped') setStage({ kind: 'answering' });
          setIsExpanded(true);
        }}
        data-inspect="PracticeCard"
      >
        <span className={`label ${styles.cardTitle} ${styles.collapsedLabel}`}>🎯 Your turn</span>
        <span className={`text-sm ${styles.collapsedPreview}`}>{question}</span>
        {statusLabel && <span className={`caption ${styles.statusBadge}`}>{statusLabel}</span>}
        <span className={styles.expandIcon} aria-hidden="true">
          <ChevronDown />
        </span>
      </button>
    );
  }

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
        setInlineAttemptId(result.attempt_id);
        setInlineSelfCheck(null);
        setStage({ kind: 'explaining', reply: text });
        onExplain(text, result.attempt_id);
      }
    } catch {
      setInlineAttemptId(null);
      setInlineSelfCheck(null);
      setStage({ kind: 'explaining', reply: text });
      onExplain(text, null);
    }
  };

  const yours = (text: string) => (
    <p className={`text-sm ${styles.yours}`}>
      <span className={styles.yoursLabel}>Your answer:</span> {formatLatexToUnicode(text)}
    </p>
  );

  const handlePaste = (event: React.ClipboardEvent<HTMLTextAreaElement>) => {
    if (listening) return;
    const pasted = event.clipboardData?.getData('text/plain') ?? '';
    if (!containsLatexMath(pasted)) return;

    event.preventDefault();
    const cleaned = formatLatexToUnicode(pasted);
    const el = event.currentTarget;
    const start = el.selectionStart ?? el.value.length;
    const end = el.selectionEnd ?? el.value.length;

    // Prefer execCommand so browsers keep native Undo (Ctrl+Z / Cmd+Z) history.
    let inserted = false;
    if (typeof document !== 'undefined' && typeof document.execCommand === 'function') {
      try {
        inserted = document.execCommand('insertText', false, cleaned);
      } catch {
        inserted = false;
      }
    }

    if (inserted) {
      setReply(el.value);
      return;
    }

    const next = el.value.slice(0, start) + cleaned + el.value.slice(end);
    const maxLen = el.maxLength > 0 ? el.maxLength : undefined;
    const capped = maxLen !== undefined ? next.slice(0, maxLen) : next;
    pendingCaret.current = Math.min(start + cleaned.length, capped.length);
    setReply(capped);
  };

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
      <div className={styles.cardHeader}>
        <p className={`label ${styles.cardTitle}`}>🎯 Your turn</p>
        <div className={styles.cardHeaderActions}>
          {statusLabel && <span className={`caption ${styles.statusBadge}`}>{statusLabel}</span>}
          <button
            type="button"
            className={styles.collapseBtn}
            aria-expanded={true}
            aria-label="Collapse Your turn"
            onClick={() => {
              transcriber.cancel();
              setIsExpanded(false);
            }}
          >
            <span>Collapse</span>
            <ChevronUp aria-hidden="true" />
          </button>
        </div>
      </div>
      <p className="text weight-medium">{question}</p>

      {stage.kind === 'answering' && !hasExplanation && (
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
              onPaste={handlePaste}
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
                setIsExpanded(false);
              }}
            >
              Skip
            </Button>
          </div>
        </form>
      )}

      {stage.kind === 'answering' && !hasExplanation && hint === 'loading' && (
        <p className={`text-sm ${styles.status}`} role="status">
          Finding a hint…
        </p>
      )}
      {stage.kind === 'answering' && !hasExplanation && hint === 'none' && (
        <p className={`text-sm ${styles.status}`} role="status">
          No hint for this one. Try your best answer: you will see the right one after.
        </p>
      )}
      {stage.kind === 'answering' && !hasExplanation && hint && typeof hint === 'object' && (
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
                setStage({ kind: 'checked', reply: stage.reply, answer: stage.answer, gotIt: true, attemptId: stage.attemptId });
              }}
            >
              👍 I had it
            </Chip>
            <Chip
              onClick={() => {
                if (stage.attemptId) onSelfCheck(stage.attemptId, false);
                setStage({ kind: 'checked', reply: stage.reply, answer: stage.answer, gotIt: false, attemptId: stage.attemptId });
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
            {selfCheckNote(stage.gotIt, stage.attemptId !== null, offline)}
          </p>
          {onProgress && (
            <Button variant="text" onClick={onProgress}>
              📈 See my practice
            </Button>
          )}
        </>
      )}

      {(stage.kind === 'explaining' || (hasExplanation && stage.kind === 'answering')) && (
        <>
          {submittedReply && yours(submittedReply)}
          {isWriting && (
            <p className={`text-sm ${styles.status}`} role="status">
              Your answer is saved. Writing the right answer here...
            </p>
          )}
          {!isWriting && explanation?.text && resolvedSelfCheck === null && (
            <p className={`text-sm ${styles.status}`} role="status">
              Here is the answer. Compare it with yours:
            </p>
          )}
          {explanation?.text && (
            <>
              {/* data-speaking: the chat follows these words as the voice reads them, as it does an answer's. */}
              <div className={`text ${styles.modelAnswer}`} data-speaking={explanation.speaking ? 'true' : undefined}>
                <MarkdownRenderer content={explanation.text} activeWordIndex={explanation.speaking ? explanation.spokenWord : undefined} spokenWord={explanation.speaking ? explanation.spokenWord : undefined} />
              </div>
              {!explanation.streaming && explanation.source && <SourceLine label={explanation.source.label} detail={explanation.source.detail} />}
              {!explanation.streaming && explanation.notFromBooks && !explanation.source && <NotFromBooksLine />}
            </>
          )}
          {!isWriting && (Boolean(explanation?.text) || resolvedSelfCheck !== null || resolvedAttemptId !== null) && (
            resolvedSelfCheck === null ? (
              <div className={styles.row} role="group" aria-label="Did you have it?">
                <Chip className={styles.primaryChip} onClick={() => { if (resolvedAttemptId) onSelfCheck(resolvedAttemptId, true); setInlineSelfCheck('got_it'); }}>👍 I had it</Chip>
                <Chip onClick={() => { if (resolvedAttemptId) onSelfCheck(resolvedAttemptId, false); setInlineSelfCheck('missed'); }}>🤔 I missed something</Chip>
              </div>
            ) : (
              <>
                <p className={`text-sm ${styles.status}`} role="status">
                  {selfCheckNote(resolvedSelfCheck === 'got_it', resolvedAttemptId !== null, offline)}
                </p>
                {onProgress && <Button variant="text" onClick={onProgress}>📈 See my practice</Button>}
              </>
            )
          )}
        </>
      )}
    </div>
  );
}

/** What the card says after "I had it" or "I missed something". It says the answer is saved in
 *  My practice only when the attempt was saved: with no attempt id nothing was (review of #85). */
export function selfCheckNote(gotIt: boolean, saved: boolean, offline = false): string {
  if (gotIt) return saved ? '🌟 Great work! It is saved in My practice.' : '🌟 Great work!';
  const next = offline ? 'Make It Simpler' : 'Explain another way';
  return saved
    ? `Saved in My practice to revise. Tap “${next}” to see it differently.`
    : `Tap “${next}” to see it differently.`;
}
