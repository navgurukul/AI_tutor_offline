import { useEffect, useState } from 'react';

import type { Profile } from '@/api/types';
import { findMockChat, MOCK_CHATS, MOCK_STUDENT } from '@/features/chat/mockChats';
import { ChatPage } from '@/features/chat/pages/ChatPage';
import { messages } from '@/shared/constants/messages';

import { chatHash, NEW_CHAT_HASH, useHashRoute } from './routes';

// Students can't choose a class or subject yet. Upload Class 9 Science books to the local
// library for grounded answers; the test profile uses sample passages for this same class.
const PROFILE: Profile = { grade: 9, subject: 'science' };

export function App() {
  const { route, navigate } = useHashRoute();
  const [newChatKey, setNewChatKey] = useState(0);

  const activeChat = route.name === 'chat' ? (findMockChat(route.chatId) ?? null) : null;
  // Any other address, or a chat that isn't in the history, opens a new chat.
  const known = route.name === 'new-chat' || activeChat !== null;
  useEffect(() => {
    if (!known) navigate(NEW_CHAT_HASH, { replace: true });
  }, [known, navigate]);

  function newChat() {
    setNewChatKey((key) => key + 1);
    navigate(NEW_CHAT_HASH);
  }

  return (
    <ChatPage
      profile={PROFILE}
      profileName={messages.profile.defaultName}
      student={MOCK_STUDENT}
      chats={MOCK_CHATS}
      activeChat={activeChat}
      newChatKey={newChatKey}
      onNewChat={newChat}
      onOpenChat={(chatId) => navigate(chatHash(chatId))}
    />
  );
}
