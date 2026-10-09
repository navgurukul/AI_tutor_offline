import { useState } from 'react';

import type { Profile } from '../api/types';
import { TutorPage } from '../features/tutor/TutorPage';

// Students can't choose a class or subject yet. Every conversation is Class 9 Science, the book
// the backend's sample passages come from until real retrieval lands.
const PROFILE: Profile = { grade: 9, subject: 'science' };

export function App() {
  // A new key gives a new, empty conversation.
  const [conversation, setConversation] = useState(0);

  return (
    <TutorPage
      key={conversation}
      profile={PROFILE}
      profileName="Class 9 Science"
      onNewChat={() => setConversation((n) => n + 1)}
    />
  );
}
