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
}

export function MessageList({
  conversationId = null,
  messages: rawMessages,
  thinking,
  error,
  speechNotice = null,
  speakingId,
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
  const previousConversationId = useRef(conversationId);
  const previousMessageCount = useRef(messages.length);
  const previousAnswer = useRef({ id: '', length: 0 });
  const previousLayoutState = useRef(
    `${thinking?.steps.length ?? 0}:${Boolean(error)}:${Boolean(speechNotice)}`,
  );
  const ttsFollowEnabledRef = useRef(true);
  const followingScrollUntilRef = useRef(0);
  const ttsScrollAnimatorRef = useRef<TtsScrollAnimator | null>(null);
  const ttsScrollTargetRef = useRef<number | null>(null);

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
    if (performance.now() < followingScrollUntilRef.current) return;
    if (ttsScrollAnimatorRef.current?.isAnimating()) return;
    const isAtBottom = container.scrollHeight - container.scrollTop <= container.clientHeight + 50;
    autoScrollAllowedRef.current = isAtBottom;
    if (speakingId) {
      const wasFollowing = ttsFollowEnabledRef.current;
      ttsFollowEnabledRef.current = false;

      const activeAnswer = container.querySelector<HTMLElement>('article[data-speaking="true"]');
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
        if (!wasFollowing && !decision.shouldScroll) ttsFollowEnabledRef.current = true;
      }
      return;
    }
  };

  const suspendTtsForManualScroll = () => {
    if (!speakingId) return;
    ttsScrollAnimatorRef.current?.cancel();
    followingScrollUntilRef.current = 0;
    ttsFollowEnabledRef.current = false;
    ttsScrollTargetRef.current = null;
  };

  useEffect(() => {
    ttsFollowEnabledRef.current = true;
    ttsScrollTargetRef.current = null;
    if (!speakingId) {
      ttsScrollAnimatorRef.current?.cancel();
      followingScrollUntilRef.current = 0;
    }
  }, [speakingId]);

  useEffect(() => {
    if (!speakingId || spokenWord < 0) return;
    const timeout = window.setTimeout(() => {
      const container = chatContainerRef.current;
      if (!container || !ttsFollowEnabledRef.current) return;
      const activeAnswer = container.querySelector<HTMLElement>('article[data-speaking="true"]');
      // A short reply under a support card: following its words would scroll the card's title
      // and numbers out of view.
      if (activeAnswer?.previousElementSibling?.getAttribute('data-inspect') === 'SupportCard') return;
      const activeWord = activeAnswer?.querySelector<HTMLElement>(`[data-word-index="${spokenWord}"]`);
      if (!activeWord) return;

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

  useEffect(() => () => ttsScrollAnimatorRef.current?.cancel(), []);

  useLayoutEffect(() => {
    const id = lastMessage?.role === 'tutor' ? lastMessage.id : '';
    const length = id ? lastMessage!.text.length + (lastMessage!.provisional?.length ?? 0) : 0;
    const previous = previousAnswer.current;
    if (
      id && length > (previous.id === id ? previous.length : 0) &&
      autoScrollAllowedRef.current && chatContainerRef.current
    ) {
      chatContainerRef.current.scrollTop = chatContainerRef.current.scrollHeight;
    }
    previousAnswer.current = { id, length };
  }, [lastMessage?.id, lastMessage?.role, lastMessage?.text, lastMessage?.provisional]);

  useEffect(() => {
    const container = chatContainerRef.current;
    if (!container) return;
    const conversationChanged = previousConversationId.current !== conversationId;
    const messageCountChanged = previousMessageCount.current !== messages.length;
    const layoutState = `${thinking?.steps.length ?? 0}:${Boolean(error)}:${Boolean(speechNotice)}`;
    const layoutStateChanged = previousLayoutState.current !== layoutState;
    const target = messageListScrollTarget({
      conversationChanged,
      messageCountChanged,
      layoutStateChanged,
      lastMessageRole: lastMessage?.role,
      generating: isGenerating,
      userScrolledAway: !autoScrollAllowedRef.current,
    });

    // The support card above the latest reply: kept in view from its top, title and numbers first.
    const cardAbove = lastMessage?.role === 'tutor' && lastMessage.supportCardAfter
      ? Array.from(container.querySelectorAll<HTMLElement>('[data-inspect="SupportCard"]')).at(-1)
      : undefined;
    if (target === 'answer-start') {
      if (cardAbove) cardAbove.scrollIntoView({ block: 'start' });
      else container.scrollTop = container.scrollHeight;
    } else if (target === 'bottom') {
      if (cardAbove) cardAbove.scrollIntoView({ block: 'start' });
      else container.scrollTop = container.scrollHeight;
    }

    if (conversationChanged || (messageCountChanged && lastMessage?.role === 'student')) {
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
      onPointerDown={suspendTtsForManualScroll}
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
                fresh={!known.has(message.id)}
                model={message.model}
                speaking={message.id === speakingId}
                spokenWord={spokenWord}
                onHearAgain={onSpeak ? () => onSpeak(message) : undefined}
                onStop={onStopSpeaking}
                // A withdrawn answer's replacement has nothing to simplify.
                onExplainSimpler={
                  onExplainSimpler && !message.withdrawn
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
