import { useState } from 'react';

import type { Profile } from '@/api/types';
import { TutorPage } from '@/features/tutor/TutorPage';
import { messages } from '@/constants/messages';

// Students can't choose a class or subject yet. Every conversation is Class 10 Science, the
// first book of the curated corpus (05 §6).
const PROFILE: Profile = { grade: 10, subject: 'science' };

export function App() {
  // A new key gives a new, empty conversation.
  const [conversation, setConversation] = useState(0);

  return (
    <TutorPage
      key={conversation}
      profile={PROFILE}
      profileName={messages.profile.defaultName}
      onNewChat={() => setConversation((n) => n + 1)}
    />
  );
}
