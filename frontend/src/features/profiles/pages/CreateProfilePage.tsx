import { Button } from '@/shared/components/Button';

import { PlaceholderPage } from '../components/PlaceholderPage';
import { profileMessages } from '../messages';

interface CreateProfilePageProps {
  onCancel: () => void;
}

/** Make a new profile. A placeholder until its design lands. */
export function CreateProfilePage({ onCancel }: CreateProfilePageProps) {
  const { create } = profileMessages;
  return (
    <PlaceholderPage title={create.title}>
      <Button variant="outline" onClick={onCancel}>
        {create.cancel}
      </Button>
    </PlaceholderPage>
  );
}
