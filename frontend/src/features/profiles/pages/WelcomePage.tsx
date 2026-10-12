import { Button } from '@/shared/components/Button';

import { PlaceholderPage } from '../components/PlaceholderPage';
import { profileMessages } from '../messages';

interface WelcomePageProps {
  onStart: () => void;
}

/** The home page the app opens on. A placeholder until its design lands. */
export function WelcomePage({ onStart }: WelcomePageProps) {
  const { welcome } = profileMessages;
  return (
    <PlaceholderPage title={welcome.title}>
      <Button onClick={onStart}>{welcome.start}</Button>
    </PlaceholderPage>
  );
}
