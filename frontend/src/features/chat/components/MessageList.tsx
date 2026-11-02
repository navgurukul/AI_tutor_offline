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
  const chatContainerRef = useRef<HTMLDivElement>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const [autoScrollAllowed, setAutoScrollAllowed] = useState(true);

  // Messages already there when this chat opened don't animate in.
  const [known] = useState(() => new Set(messages.map((message) => message.id)));
  const perchOn = messages.findLast((message) => message.role === 'student')?.id;

  const isGenerating = busy;
  const lastMessage = messages.at(-1);
  const currentStreamingText = isGenerating && lastMessage?.role === 'tutor' ? lastMessage.text : '';

  // Handle manual scroll detection
  const handleScroll = () => {
    const container = chatContainerRef.current;
    if (!container) return;
    const isAtBottom = container.scrollHeight - container.scrollTop <= container.clientHeight + 50;
    if (!isAtBottom) {
      setAutoScrollAllowed(false);
    } else {
      setAutoScrollAllowed(true);
    }
  };

  // Auto-scroll smoothly ONLY when AI is actively generating text and user has not scrolled away
  useEffect(() => {
    if (isGenerating && autoScrollAllowed) {
      messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
    }
  }, [currentStreamingText, isGenerating, autoScrollAllowed]);

  // Reset auto-scroll allowed state when user submits a new prompt or generation starts
  const prevMessagesLength = useRef(messages.length);
  useEffect(() => {
    if (messages.length > prevMessagesLength.current) {
      const latest = messages.at(-1);
      if (latest?.role === 'student') {
        setAutoScrollAllowed(true);
      }
    }
    prevMessagesLength.current = messages.length;
  }, [messages.length, messages]);

  useEffect(() => {
    if (isGenerating) {
      setAutoScrollAllowed(true);
    }
  }, [isGenerating]);

  // Older chats or newly opened chats load at bottom directly without smooth scroll animation
  useEffect(() => {
    if (chatContainerRef.current) {
      chatContainerRef.current.scrollTop = chatContainerRef.current.scrollHeight;
    }
  }, [messages.length, thinking?.steps.length, error]);

  if (messages.length === 0) {
    return null;
  }

  return (
    <div
      className={styles.scroller}
      ref={chatContainerRef}
      onScroll={handleScroll}
    >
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
