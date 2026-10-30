import { useEffect, useRef, useState } from 'react';
import type { Problem } from '../../../api/types';
import StatusBanner from '../../../shared/components/StatusBanner';
import type { Animal } from '../../../shared/utils/animals';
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
  animal?: Animal;
  onSpeak?: (message: ChatMessage) => void;
  onStopSpeaking?: () => void;
  onExplainSimpler?: (about: string) => void;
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
  animal,
  onSpeak,
  onStopSpeaking,
  onExplainSimpler,
  onRetry,
  hearing: _hearing = false,
  transcript: _transcript = '',
}: MessageListProps) {
  const scrollerRef = useRef<HTMLDivElement>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  // Messages already there when this chat opened don't animate in.
  const [known] = useState(() => new Set(messages.map((message) => message.id)));
  const perchOn = messages.findLast((message) => message.role === 'student')?.id;

  const isGenerating = busy;
  const lastMessage = messages.at(-1);
  const currentStreamingText = isGenerating && lastMessage?.role === 'tutor' ? lastMessage.text : '';

  // Safe auto-scroll ONLY when AI is actively generating text
  useEffect(() => {
    if (isGenerating) {
      messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
    }
  }, [currentStreamingText, isGenerating]); // Only depend on streaming states

  useEffect(() => {
    if (scrollerRef.current) {
      scrollerRef.current.scrollTop = scrollerRef.current.scrollHeight;
    }
  }, [messages.length, thinking?.steps.length, error]);

  if (messages.length === 0) {
    return null;
  }

  return (
    <div className={styles.scroller} ref={scrollerRef}>
      <div className={styles.column} role="log" aria-label="Conversation">
        {messages.map((message) =>
          message.role === 'student' ? (
            <MessageStudent
              key={message.id}
              small={message.small}
              fresh={!known.has(message.id)}
              perch={message.id === perchOn ? animal : undefined}
              perchKey={message.id}
            >
              {message.text}
            </MessageStudent>
          ) : (
            <TutorAnswer
              key={message.id}
              text={message.text}
              source={message.source}
              fresh={!known.has(message.id)}
              speaking={message.id === speakingId}
              spokenWord={spokenWord}
              onHearAgain={onSpeak ? () => onSpeak(message) : undefined}
              onStop={onStopSpeaking}
              onExplainSimpler={onExplainSimpler ? () => onExplainSimpler(message.text) : undefined}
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

        <div ref={messagesEndRef} />
      </div>
    </div>
  );
}

export default MessageList;
