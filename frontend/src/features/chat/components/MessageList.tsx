import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import type { Problem } from '../../../api/types';
import StatusBanner from '../../../shared/components/StatusBanner';
import type { Animal } from '../../../shared/utils/animals';
import type { PracticeExplanation } from '../../practice/PracticeCard';
import { splitPractice } from '../../practice/practiceText';
import type { ChatMessage, ThinkingState } from '../chatTypes';
import MessageStudent from './MessageStudent';
import ThinkingSteps from './ThinkingSteps';
import SupportCard from './SupportCard';
import TutorAnswer from './TutorAnswer';
import styles from './Conversation.module.css';
import { messageListScrollTarget, spokenWordScrollResult, TtsScrollAnimator, shouldUpdateTtsScroll } from './messageListScroll';
import { readingLine } from './readingLine';

// What the voice is reading: an answer, or the explanation inside a Your turn card.
const SPEAKING = '[data-speaking="true"]';

/** The support card with an answer, as the voice reads it: its own id, so reading the numbers
 * again doesn't highlight the answer's words. */
function cardUnder(message: ChatMessage): ChatMessage {
  return { ...message, id: `${message.id}:card`, text: message.supportCardAfter?.spoken ?? '' };
}

interface MessageListProps {
  conversationId?: string | null;
  messages: ChatMessage[];
  thinking: ThinkingState | null;
  error: Problem | null;
  speechNotice?: string | null;
  speakingId: string | null;
  // The answer the voice read to its end; null when it was stopped.
  spokeToEnd?: string | null;
  spokenWord: number;
  busy?: boolean;
  animal?: Animal;
  onSpeak?: (message: ChatMessage) => void;
  onStopSpeaking?: () => void;
  onExplainSimpler?: (about: string, turnId?: string) => void;
  onRetry?: () => void;
  hearing?: boolean;
  transcript?: string;
  // Under the conversation, once nothing is being answered: what the student can do next.
  footer?: ReactNode;
  // Renders the persistent Your Turn card for a tutor turn with a practice question.
  renderPractice?: (
    message: ChatMessage,
    question: string,
    isActiveTurn: boolean,
    explanation?: PracticeExplanation,
  ) => ReactNode;
  // Shown inside this answer, above Make It Simpler: the quick-action chips.
  beforeActions?: ReactNode;
  beforeActionsFor?: string;
  // The sentence being read once the student has scrolled it out of view, null while it is in view.
  onReadingAway?: (line: string | null) => void;
  // Goes up by one each time the student asks to go back to where the voice is.
  jumpToReading?: number;
}

export function MessageList({
  conversationId = null,
  messages: rawMessages,
  thinking,
  error,
  speechNotice = null,
  speakingId,
  spokeToEnd = null,
  spokenWord,
  busy = false,
  animal,
  onSpeak,
  onStopSpeaking,
  onExplainSimpler,
  onRetry,
  hearing: _hearing = false,
  transcript: _transcript = '',
  footer,
  renderPractice,
  beforeActions,
  beforeActionsFor,
  onReadingAway,
  jumpToReading = 0,
}: MessageListProps) {
  const { messages, explanationsByTurnId } = useMemo(() => {
    const visible: ChatMessage[] = [];
    const grouped = new Map<string, { student?: ChatMessage; tutor?: ChatMessage }>();
    for (const m of rawMessages) {
      if (!m.practiceTurnId) {
        visible.push(m);
        continue;
      }
      const prev = grouped.get(m.practiceTurnId);
      grouped.set(m.practiceTurnId, m.role === 'student' ? { student: m } : { ...prev, tutor: m });
    }
    return { messages: visible, explanationsByTurnId: grouped };
  }, [rawMessages]);

  const chatContainerRef = useRef<HTMLDivElement>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const autoScrollAllowedRef = useRef(true);
  const previousConversationId = useRef<string | null | undefined>(undefined);
  const previousMessageCount = useRef(0);
  const previousLayoutState = useRef(
    `${thinking?.steps.length ?? 0}:${Boolean(error)}:${Boolean(speechNotice)}`,
  );
  const ttsFollowEnabledRef = useRef(true);
  const followingScrollUntilRef = useRef(0);
  // Until when a scroll counts as the student's own. Scrolls the app makes itself (a Your turn card
  // bringing itself into view, the column resizing) must not read as the student scrolling away.
  const studentScrollUntilRef = useRef(0);
  const previousSpeakingId = useRef(speakingId);
  // With following off: where the word being read was when last on screen, or null when it wasn't.
  const wordSeenRef = useRef<number | null>(null);
  const ttsScrollAnimatorRef = useRef<TtsScrollAnimator | null>(null);
  const ttsScrollTargetRef = useRef<number | null>(null);
  const awayLineRef = useRef<string | null>(null);
  const previousJump = useRef(jumpToReading);

  // Messages already there when this chat opened don't animate in.
  const [known] = useState(() => new Set(messages.map((message) => message.id)));
  const perchOn = messages.findLast((message) => message.role === 'student')?.id;

  const lastRawMessage = rawMessages.at(-1);
  const isGenerating = busy && Boolean(lastRawMessage && !lastRawMessage.practiceTurnId);
  const lastMessage = messages.at(-1);

  // Handle manual scroll detection
  const handleScroll = () => {
    const container = chatContainerRef.current;
    if (!container) return;
    const now = performance.now();
    if (now > studentScrollUntilRef.current) return;
    // A fling keeps scrolling after the finger lifts: still the student's.
    studentScrollUntilRef.current = now + 300;
    if (now < followingScrollUntilRef.current) return;
    if (ttsScrollAnimatorRef.current?.isAnimating()) return;
    // Where the student left the chat counts while the voice reads too: once it stops, nothing
    // that changes under them should pull them back down.
    autoScrollAllowedRef.current = container.scrollHeight - container.scrollTop <= container.clientHeight + 50;
    if (speakingId) {
      ttsFollowEnabledRef.current = false;

      const activeAnswer = container.querySelector<HTMLElement>(SPEAKING);
      const activeWord = activeAnswer?.querySelector<HTMLElement>(`[data-word-index="${spokenWord}"]`);
      if (activeWord) {
        const containerRect = container.getBoundingClientRect();
        const wordRect = activeWord.getBoundingClientRect();
        const decision = spokenWordScrollResult({
          containerTop: containerRect.top,
          containerHeight: containerRect.height,
          wordTop: wordRect.top,
          wordHeight: wordRect.height,
        });
        // Scrolled back to the word being read: follow the voice again.
        if (!decision.shouldScroll) ttsFollowEnabledRef.current = true;
        wordSeenRef.current = onScreen(container, activeWord);
        reportAway(container, activeWord);
      }
      return;
    }
    const isAtBottom = container.scrollHeight - container.scrollTop <= container.clientHeight + 50;
    if (!isAtBottom) {
      autoScrollAllowedRef.current = false;
    } else {
      autoScrollAllowedRef.current = true;
    }
  };

  // The word's top if it is on screen, even faint in the faded edges; null when scrolled out of view.
  const onScreen = (container: HTMLElement, word: HTMLElement) => {
    const box = container.getBoundingClientRect();
    const rect = word.getBoundingClientRect();
    const middle = rect.top + rect.height / 2;
    return middle >= box.top && middle <= box.bottom ? rect.top : null;
  };

  // Tells the page whether the voice is out of the student's view, so the mascot can show where it is.
  const reportAway = (container: HTMLElement | null, word: HTMLElement | null | undefined) => {
    const away = container && word && !ttsFollowEnabledRef.current && onScreen(container, word) === null;
    const line = away ? readingLine(word) || null : null;
    if (line === awayLineRef.current) return;
    awayLineRef.current = line;
    onReadingAway?.(line);
  };

  const markStudentScroll = () => {
    studentScrollUntilRef.current = performance.now() + 900;
  };

  const suspendTtsForManualScroll = () => {
    markStudentScroll();
    if (!speakingId) return;
    ttsScrollAnimatorRef.current?.cancel();
    followingScrollUntilRef.current = 0;
    ttsFollowEnabledRef.current = false;
    ttsScrollTargetRef.current = null;
  };

  useEffect(() => {
    const finished = previousSpeakingId.current;
    previousSpeakingId.current = speakingId;
    // Away from the words (the bubble by the mascot was showing) counts as not following.
    const wasFollowing = ttsFollowEnabledRef.current && awayLineRef.current === null;
    ttsFollowEnabledRef.current = true;
    wordSeenRef.current = null;
    ttsScrollTargetRef.current = null;
    reportAway(null, null);
    if (speakingId) return;
    ttsScrollAnimatorRef.current?.cancel();
    followingScrollUntilRef.current = 0;

    // The newest answer finished aloud and the student let the chat follow it: bring what is under
    // it (the quick actions, the Your turn card) into view, as the voice would have kept going.
    // Not when the student stopped the voice to read by themselves, and not under a support card,
    // whose title and numbers would scroll out of view.
    const container = chatContainerRef.current;
    if (!container || !finished || finished !== spokeToEnd || !wasFollowing) return;
    if (finished !== lastMessage?.id || lastMessage.supportCard || lastMessage.supportCardAfter) return;
    const bottom = container.scrollHeight - container.clientHeight;
    if (bottom - container.scrollTop < 8) return;
    const reducedMotion = typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    ttsScrollAnimatorRef.current ??= new TtsScrollAnimator();
    ttsScrollAnimatorRef.current.moveTo(container, bottom, reducedMotion);
    // lastMessage and spokeToEnd are read when the voice stops, not reasons to run again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [speakingId]);

  useEffect(() => {
    if (!speakingId || spokenWord < 0) return;
    const timeout = window.setTimeout(() => {
      const container = chatContainerRef.current;
      if (!container) return;
      const activeAnswer = container.querySelector<HTMLElement>(SPEAKING);
      const activeWord = activeAnswer?.querySelector<HTMLElement>(`[data-word-index="${spokenWord}"]`);
      if (!activeWord) return;
      // A short reply under a support card: following its words would scroll the card's title
      // and numbers out of view. The bubble by the mascot still moves on with the voice.
      if (activeAnswer?.previousElementSibling?.getAttribute('data-inspect') === 'SupportCard') {
        reportAway(container, activeWord);
        return;
      }

      const containerRect = container.getBoundingClientRect();
      const wordRect = activeWord.getBoundingClientRect();
      const decision = spokenWordScrollResult({
        containerTop: containerRect.top,
        containerHeight: containerRect.height,
        wordTop: wordRect.top,
        wordHeight: wordRect.height,
      });

      if (!ttsFollowEnabledRef.current) {
        if (performance.now() < studentScrollUntilRef.current) return;
        const seenAt = wordSeenRef.current;
        wordSeenRef.current = onScreen(container, activeWord);
        // The student scrolled but kept the words on screen, and the voice has gone down to a new
        // line low in the view: follow it again. Scrolled far away, the word was off screen already.
        const newLineBelow = seenAt !== null && wordRect.top > seenAt + wordRect.height / 2
          && wordRect.top > containerRect.top + containerRect.height / 2;
        if (!newLineBelow || !decision.shouldScroll) {
          reportAway(container, activeWord);
          return;
        }
        ttsFollowEnabledRef.current = true;
        reportAway(container, activeWord);
      }
      if (!decision.shouldScroll) return;

      const target = container.scrollTop + decision.scrollDelta;
      if (!shouldUpdateTtsScroll(ttsScrollTargetRef.current, target)) return;
      ttsScrollTargetRef.current = target;
      followingScrollUntilRef.current = performance.now() + 1200;
      const reducedMotion = typeof window.matchMedia === 'function'
        && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      ttsScrollAnimatorRef.current ??= new TtsScrollAnimator();
      ttsScrollAnimatorRef.current.moveTo(container, target, reducedMotion);
    }, 120);
    return () => window.clearTimeout(timeout);
  }, [speakingId, spokenWord]);

  // The student tapped the bubble by the mascot: back to the word being read, and follow it again.
  useEffect(() => {
    if (previousJump.current === jumpToReading) return;
    previousJump.current = jumpToReading;
    const container = chatContainerRef.current;
    const activeWord = container
      ?.querySelector<HTMLElement>(SPEAKING)
      ?.querySelector<HTMLElement>(`[data-word-index="${spokenWord}"]`);
    if (!container || !activeWord) return;
    ttsFollowEnabledRef.current = true;
    wordSeenRef.current = null;
    reportAway(container, activeWord);
    const containerRect = container.getBoundingClientRect();
    const wordRect = activeWord.getBoundingClientRect();
    const decision = spokenWordScrollResult({
      containerTop: containerRect.top,
      containerHeight: containerRect.height,
      wordTop: wordRect.top,
      wordHeight: wordRect.height,
    });
    if (!decision.shouldScroll) return;
    const target = container.scrollTop + decision.scrollDelta;
    ttsScrollTargetRef.current = target;
    followingScrollUntilRef.current = performance.now() + 1200;
    const reducedMotion = typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    ttsScrollAnimatorRef.current ??= new TtsScrollAnimator();
    ttsScrollAnimatorRef.current.moveTo(container, target, reducedMotion);
    // Only the tap moves the chat; the word is read at that moment.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jumpToReading]);

  useEffect(() => () => {
    ttsScrollAnimatorRef.current?.cancel();
    // Gone (My Preferences opened, say): the bubble mustn't keep a phrase from before.
    if (awayLineRef.current !== null) onReadingAway?.(null);
    // onReadingAway is the page's state setter, the same on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useLayoutEffect(() => {
    const container = chatContainerRef.current;
    if (!container) {
      if (conversationId === null && messages.length === 0) {
        previousConversationId.current = undefined;
        previousMessageCount.current = 0;
      }
      return;
    }
    const conversationChanged = previousConversationId.current !== conversationId;
    const messageCountChanged = previousMessageCount.current !== messages.length;
    const initialLoad = previousMessageCount.current === 0 && messages.length > 0 && !isGenerating;
    const layoutState = `${thinking?.steps.length ?? 0}:${Boolean(error)}:${Boolean(speechNotice)}`;
    const layoutStateChanged = previousLayoutState.current !== layoutState;
    const target = initialLoad
      ? 'bottom'
      : messageListScrollTarget({
          conversationChanged,
          messageCountChanged,
          layoutStateChanged,
          lastMessageRole: lastMessage?.role,
          generating: isGenerating,
          userScrolledAway: !autoScrollAllowedRef.current,
        });

    // A support card above the latest reply, or in place of it: kept in view from its top, title and
    // numbers first.
    const card = lastMessage?.role === 'tutor' && (lastMessage.supportCard || lastMessage.supportCardAfter)
      ? Array.from(container.querySelectorAll<HTMLElement>('[data-inspect="SupportCard"]')).at(-1)
      : undefined;
    if (target === 'answer-start') {
      // Every answer carries the marker; the new one is the last.
      const answerStart = Array.from(container.querySelectorAll<HTMLElement>('[data-answer-start="true"]')).at(-1);
      (card ?? answerStart)?.scrollIntoView({ block: 'start' });
      // The student reads from the start: a notice or the thinking steps going away mustn't pull them
      // down. handleScroll ignores the app's own scrolls, so this doesn't happen by itself.
      autoScrollAllowedRef.current = false;
    } else if (target === 'bottom') {
      if (card) card.scrollIntoView({ block: 'start' });
      else container.scrollTop = container.scrollHeight;
    }

    if (conversationChanged || initialLoad || (messageCountChanged && lastMessage?.role === 'student')) {
      autoScrollAllowedRef.current = true;
    }
    previousConversationId.current = conversationId;
    previousMessageCount.current = messages.length;
    previousLayoutState.current = layoutState;
  }, [
    conversationId,
    messages.length,
    thinking?.steps.length,
    error,
    speechNotice,
    isGenerating,
    lastMessage?.role,
    lastMessage?.supportCard,
    lastMessage?.supportCardAfter,
  ]);

  if (messages.length === 0) {
    return null;
  }

  return (
    <div
      className={styles.scroller}
      ref={chatContainerRef}
      onScroll={handleScroll}
      onWheel={suspendTtsForManualScroll}
      onTouchStart={suspendTtsForManualScroll}
      onTouchMove={markStudentScroll}
      // On the scroller itself, not a message: the student grabbed the scrollbar.
      onPointerDown={(event) => (event.target === event.currentTarget ? suspendTtsForManualScroll() : markStudentScroll())}
      onKeyDown={markStudentScroll}
    >
      <div className={styles.column} role="log" aria-label="Conversation">
        {messages.map((message, index) => {
          const isLastMessage = index === messages.length - 1;
          const isStreamingThis = isGenerating && isLastMessage && lastRawMessage?.id === message.id;
          const split =
            message.role === 'tutor' && message.turnId && !isStreamingThis
              ? splitPractice(message.text)
              : null;
          // Never a Your turn card under a support card: a quiz there reads as not listening.
          // The backend leaves the question out of these answers; the text still loses any
          // that an older turn has.
          const practiceQuestion =
            message.supportCard || message.supportCardAfter ? null : (split?.question ?? null);
          const linked = message.turnId && practiceQuestion ? explanationsByTurnId.get(message.turnId) : undefined;
          const attempt = message.practiceAttempt;
          const explanation: PracticeExplanation | undefined =
            linked && (linked.student || linked.tutor)
              ? {
                  reply: linked.student?.text.replace(/^My answer:\s*/i, '') ?? attempt?.reply,
                  text: linked.tutor?.text ?? '',
                  source: linked.tutor?.source,
                  notFromBooks: linked.tutor?.notFromBooks,
                  streaming: Boolean(busy && (!linked.tutor || linked.tutor.id === lastRawMessage?.id)),
                  speaking: linked.tutor?.id === speakingId,
                  spokenWord: linked.tutor?.id === speakingId ? spokenWord : undefined,
                  attemptId: attempt?.attemptId,
                  selfCheck: attempt?.selfCheck,
                }
              : attempt
                ? {
                    reply: attempt.reply,
                    text: '',
                    streaming: false,
                    attemptId: attempt.attemptId,
                    selfCheck: attempt.selfCheck,
                  }
                : undefined;

          return message.role === 'student' ? (
            <MessageStudent
              key={message.id}
              small={message.small}
              fresh={!known.has(message.id)}
              perch={message.id === perchOn ? animal : undefined}
              perchKey={message.id}
            >
              {message.text}
            </MessageStudent>
          ) : message.supportCard ? (
            <SupportCard
              key={message.id}
              card={message.supportCard}
              fresh={!known.has(message.id)}
              speaking={message.id === speakingId}
              onReadAgain={onSpeak ? () => onSpeak(message) : undefined}
              onStop={onStopSpeaking}
            />
          ) : (
            <Fragment key={message.id}>
              {message.supportCardAfter && (
                // Above the reply: the model sensed distress, and its reply answers only that.
                <SupportCard
                  card={message.supportCardAfter}
                  fresh={!known.has(message.id)}
                  speaking={cardUnder(message).id === speakingId}
                  onReadAgain={onSpeak ? () => onSpeak(cardUnder(message)) : undefined}
                  onStop={onStopSpeaking}
                />
              )}
              <TutorAnswer
                text={split?.question ? split.body : message.text}
                provisional={message.provisional}
                previewMode={message.previewMode}
                source={message.source}
                notFromBooks={message.notFromBooks}
                fresh={!known.has(message.id)}
                model={message.model}
                speaking={message.id === speakingId}
                spokenWord={spokenWord}
                onHearAgain={onSpeak ? () => onSpeak(message) : undefined}
                onStop={onStopSpeaking}
                // A withdrawn answer's replacement, and a reply under a support card, have
                // nothing from the textbook to simplify.
                onExplainSimpler={
                  onExplainSimpler && !message.withdrawn && !message.supportCardAfter
                    ? () => onExplainSimpler(message.text, message.turnId)
                    : undefined
                }
                busy={busy}
                beforeActions={message.id === beforeActionsFor && !busy ? beforeActions : undefined}
                withdrawn={message.withdrawn}
                fading={message.fading}
                note={message.note}
              />
              {practiceQuestion && renderPractice?.(message, practiceQuestion, isLastMessage, explanation)}
            </Fragment>
          );
        })}

        {!busy && !thinking && footer}

        {thinking && <ThinkingSteps steps={thinking.steps} slow={thinking.slow} />}

        {error && (
          <StatusBanner
            tone="error"
            action={onRetry ? { label: 'Try Again', onClick: onRetry } : undefined}
          >
            {error.detail || 'Something went wrong.'}
          </StatusBanner>
        )}

        {speechNotice && <StatusBanner tone="warning">{speechNotice}</StatusBanner>}

        <div ref={messagesEndRef} />
      </div>
    </div>
  );
}

export default MessageList;
