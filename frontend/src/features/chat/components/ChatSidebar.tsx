import { Plus } from 'lucide-react';
import { useId } from 'react';

import { Avatar } from '@/shared/components/Avatar';
import { Button } from '@/shared/components/Button';
import styles from '@/styles/chat.module.css';

import type { ChatSummary, Student } from '../chatTypes';
import { chatMessages } from '../messages';
import { ChatHistoryList } from './ChatHistoryList';

interface ChatSidebarProps {
  student: Student;
  /** The student's chats, newest first. */
  chats: ChatSummary[];
  activeChatId: string | null;
  onNewChat: () => void;
  onOpenChat: (chatId: string) => void;
  /** Back to the profile list, for the next student. */
  onSwitch: () => void;
}

/** New Chat, the chats to go back to, and who is using the app. */
export function ChatSidebar({
  student,
  chats,
  activeChatId,
  onNewChat,
  onOpenChat,
  onSwitch,
}: ChatSidebarProps) {
  const headingId = useId();
  const { sidebar } = chatMessages;

  return (
    <aside className={styles.sidebar} aria-label={sidebar.label}>
      <Button variant="outline" block icon={<Plus aria-hidden="true" />} onClick={onNewChat}>
        {chatMessages.newChat}
      </Button>

      <nav className={styles.history} aria-labelledby={headingId}>
        <h2 id={headingId} className={`label ${styles.historyHeading}`}>
          {sidebar.recentChats}
        </h2>
        <ChatHistoryList chats={chats} activeChatId={activeChatId} onOpenChat={onOpenChat} />
      </nav>

      <div className={styles.profile}>
        <Avatar emoji={student.emoji} tint={student.tint} />
        <p className={`text-sm weight-bold ${styles.profileName}`}>{student.name}</p>
        <Button variant="ghost" onClick={onSwitch}>
          {sidebar.switchProfile}
        </Button>
      </div>
    </aside>
  );
}
