import { useEffect, useState } from 'react';

import type { Profile } from '@/api/types';
import { findMockChat, MOCK_CHATS, MOCK_PROFILE_ID, MOCK_STUDENT } from '@/features/chat/mockChats';
import { ChatPage } from '@/features/chat/pages/ChatPage';
import { CreateProfilePage } from '@/features/profiles/pages/CreateProfilePage';
import { ProfilePickerPage } from '@/features/profiles/pages/ProfilePickerPage';
import { WelcomePage } from '@/features/profiles/pages/WelcomePage';
import { messages } from '@/shared/constants/messages';

import { hashes, useHashRoute } from './routes';

// Students can't choose a class or subject yet. Upload Class 9 Science books to the local
// library for grounded answers; the test profile uses sample passages for this same class.
const PROFILE: Profile = { grade: 9, subject: 'science' };

// The profile pages are placeholders with one dummy profile until tutor-api serves profiles.
const PROFILES = [{ profileId: MOCK_PROFILE_ID, student: MOCK_STUDENT }];

export function App() {
  const { route, navigate } = useHashRoute();
  const [newChatKey, setNewChatKey] = useState(0);

  const known = route.name === 'chat' && route.profileId === MOCK_PROFILE_ID;
  const activeChat = known && route.chatId ? (findMockChat(route.chatId) ?? null) : null;

  // The app opens on the Welcome page, and an address it doesn't know leads there too. A chat of
  // another profile goes to the profile list, and a chat that isn't in the history to a new chat.
  useEffect(() => {
    if (route.name === 'start' || route.name === 'unknown') {
      navigate(hashes.welcome, { replace: true });
    } else if (route.name === 'chat' && !known) {
      navigate(hashes.profiles, { replace: true });
    } else if (route.name === 'chat' && route.chatId && !activeChat) {
      navigate(hashes.chat(MOCK_PROFILE_ID), { replace: true });
    }
  }, [route, known, activeChat, navigate]);

  function newChat() {
    setNewChatKey((key) => key + 1);
    navigate(hashes.chat(MOCK_PROFILE_ID));
  }

  switch (route.name) {
    case 'welcome':
      return <WelcomePage onStart={() => navigate(hashes.profiles)} />;
    case 'profiles':
      return (
        <ProfilePickerPage
          profiles={PROFILES}
          onOpen={(profileId) => navigate(hashes.chat(profileId))}
          onAdd={() => navigate(hashes.newProfile)}
        />
      );
    case 'new-profile':
      return <CreateProfilePage onCancel={() => navigate(hashes.profiles)} />;
    case 'chat':
      if (!known) return null;
      return (
        <ChatPage
          profile={PROFILE}
          profileName={messages.profile.defaultName}
          student={MOCK_STUDENT}
          chats={MOCK_CHATS}
          activeChat={activeChat}
          newChatKey={newChatKey}
          onNewChat={newChat}
          onOpenChat={(chatId) => navigate(hashes.chat(MOCK_PROFILE_ID, chatId))}
          onSwitch={() => navigate(hashes.profiles)}
        />
      );
    default:
      return null;
  }
}
