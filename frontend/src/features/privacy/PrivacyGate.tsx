import type { ReactNode } from 'react';
import { useProfileStore } from '../profiles/profileStore';
import BeforeWeStart from './BeforeWeStart';
import { needsPrivacyAnswer } from './policy';

// In front of the chat: a profile that has not answered this version of the privacy points sees
// them first. With no active profile, the chat page itself sends the student to the picker.
export default function PrivacyGate({ children }: { children: ReactNode }) {
  const { activeProfile } = useProfileStore();
  if (activeProfile && needsPrivacyAnswer(activeProfile.privacy)) {
    return <BeforeWeStart profile={activeProfile} />;
  }
  return <>{children}</>;
}
