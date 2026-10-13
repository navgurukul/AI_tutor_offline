import { useEffect, useRef } from 'react';
import type { Problem } from '../../../api/types';
import StatusBanner from '../../../shared/components/StatusBanner';
import type { ChatMessage, ThinkingState } from '../chatTypes';
import MessageStudent from './MessageStudent';
import ThinkingSteps from './ThinkingSteps';
import TutorAnswer from './TutorAnswer';
import styles from './Conversation.module.css';

interface MessageListProps {
  messages: ChatMessage[];
  thinking: ThinkingState | null;
  error: Problem | null;
  speakingId: string | null;
  spokenWord: number;
  busy?: boolean;
  onSpeak?: (message: ChatMessage) => void;
  onStopSpeaking?: () => void;
  onRetry?: () => void;
  hearing?: boolean;
  transcript?: string;
}

export function MessageList({
  messages,
  thinking,
  error,
  speakingId,
  spokenWord,
  busy = false,
  onSpeak,
  onStopSpeaking,
  onRetry,
  hearing = false,
  transcript = '',
}: MessageListProps) {
  const scrollerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (scrollerRef.current) {
      scrollerRef.current.scrollTop = scrollerRef.current.scrollHeight;
    }
  }, [messages.length, thinking?.steps.length, error, hearing, transcript]);

  if (messages.length === 0) {
    return null;
  }

  return (
    <div className={styles.scroller} ref={scrollerRef}>
      <div className={styles.column} role="log" aria-label="Conversation">
        {messages.map((message) =>
          message.role === 'student' ? (
            <MessageStudent key={message.id} small={message.small}>
              {message.text}
            </MessageStudent>
          ) : (
            <TutorAnswer
              key={message.id}
              text={message.text}
              source={message.source}
              speaking={message.id === speakingId}
              spokenWord={spokenWord}
              onHearAgain={onSpeak ? () => onSpeak(message) : undefined}
              onStop={onStopSpeaking}
              busy={busy}
            />
          ),
        )}

        {thinking && <ThinkingSteps steps={thinking.steps} slow={thinking.slow} />}

        {error && (
          <StatusBanner
            tone="error"
            action={onRetry ? { label: 'Try Again', onClick: onRetry } : undefined}
          >
            {error.detail || 'Something went wrong.'}
          </StatusBanner>
        )}
      </div>
    </div>
  );
}

export default MessageList;
