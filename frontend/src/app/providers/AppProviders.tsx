import { type ReactNode } from 'react';
import { ChatProvider } from '../../features/chat/chatStore';
import { ProfileProvider } from '../../features/profiles/profileStore';

export function AppProviders({ children }: { children: ReactNode }) {
  return (
    <ProfileProvider>
      <ChatProvider>{children}</ChatProvider>
    </ProfileProvider>
  );
}

export default AppProviders;
