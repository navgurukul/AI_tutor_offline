import type { Profile } from '@/api/types';
import styles from '@/styles/chat.module.css';

import type { ChatSummary, Exchange, Student } from '../chatTypes';
import { ChatSidebar } from '../components/ChatSidebar';
import { Conversation } from '../components/Conversation';

interface ChatPageProps {
  profile: Profile;
  /** The class and subject as students say it, such as "Class 10 Science". */
  profileName: string;
  student: Student;
  chats: ChatSummary[];
  /** The chat on screen. Null for a new chat. */
  activeChat: { id: string; exchanges: Exchange[] } | null;
  /** Changes for every new chat, so New Chat always starts an empty one. */
  newChatKey: number;
  onNewChat: () => void;
  onOpenChat: (chatId: string) => void;
  /** Back to the profile list. */
  onSwitch: () => void;
}

/** The chat screen: the sidebar, and one conversation. */
export function ChatPage({
  profile,
  profileName,
  student,
  chats,
  activeChat,
  newChatKey,
  onNewChat,
  onOpenChat,
  onSwitch,
}: ChatPageProps) {
  return (
    <div className={styles.page}>
      <ChatSidebar
        student={student}
        chats={chats}
        activeChatId={activeChat?.id ?? null}
        onNewChat={onNewChat}
        onOpenChat={onOpenChat}
        onSwitch={onSwitch}
      />
      <main className={styles.chat}>
        {/* A new key mounts a fresh conversation, which stops any answer in the old one. */}
        <Conversation
          key={activeChat?.id ?? `new-${newChatKey}`}
          profile={profile}
          profileName={profileName}
          earlier={activeChat?.exchanges ?? []}
        />
      </main>
    </div>
  );
}
