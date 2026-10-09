import styles from '@/styles/chat.module.css';

import type { ChatSummary } from '../chatTypes';
import { chatMessages } from '../messages';
import { HistoryRow } from './HistoryRow';

interface ChatHistoryListProps {
  chats: ChatSummary[];
  /** The chat on screen, highlighted in the list. Null for a new chat. */
  activeChatId: string | null;
  onOpenChat: (chatId: string) => void;
}

export function ChatHistoryList({ chats, activeChatId, onOpenChat }: ChatHistoryListProps) {
  if (chats.length === 0) {
    return <p className={`caption ${styles.historyEmpty}`}>{chatMessages.sidebar.empty}</p>;
  }
  return (
    <ul className={styles.historyList}>
      {chats.map((chat) => (
        <li key={chat.id}>
          <HistoryRow
            title={chat.title}
            active={chat.id === activeChatId}
            onClick={() => onOpenChat(chat.id)}
          />
        </li>
      ))}
    </ul>
  );
}
