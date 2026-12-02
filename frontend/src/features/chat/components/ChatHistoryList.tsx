import { useState } from 'react';
import HistoryRow from './HistoryRow';
import styles from './Sidebar.module.css';

interface ChatHistoryListProps {
  chats: { id: string; title: string }[];
  activeChatId?: string | null;
  onOpenChat?: (id: string) => void;
  isPreferencesOpen?: boolean;
}

export function ChatHistoryList({
  chats,
  activeChatId,
  onOpenChat,
  isPreferencesOpen = false,
}: ChatHistoryListProps) {
  const [known] = useState(() => new Set(chats.map((chat) => chat.id)));

  if (chats.length === 0) {
    return <p className={`caption ${styles.empty}`}>Your chats will show up here.</p>;
  }

  return (
    <ul className={styles.list}>
      {chats.map((chat) => (
        <li key={chat.id}>
          <HistoryRow
            title={chat.title}
            active={!isPreferencesOpen && chat.id === activeChatId}
            fresh={!known.has(chat.id)}
            onClick={() => onOpenChat?.(chat.id)}
          />
        </li>
      ))}
    </ul>
  );
}

export default ChatHistoryList;
