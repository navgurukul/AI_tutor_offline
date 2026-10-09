import { useState } from 'react';

import type { Profile } from '../api/types';
import { TutorPage } from '../features/tutor/TutorPage';

// Students can't choose a class or subject yet. Upload Class 9 Science books to the local
// library for grounded answers; the test profile uses sample passages for this same class.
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
