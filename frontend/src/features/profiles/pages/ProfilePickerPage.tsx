import type { Student } from '@/features/chat/chatTypes';
import { Button } from '@/shared/components/Button';

import { PlaceholderPage } from '../components/PlaceholderPage';
import { profileMessages } from '../messages';

interface ProfilePickerPageProps {
  profiles: { profileId: string; student: Student }[];
  onOpen: (profileId: string) => void;
  onAdd: () => void;
}

/** Pick who is learning. A placeholder until its design lands. */
export function ProfilePickerPage({ profiles, onOpen, onAdd }: ProfilePickerPageProps) {
  const { picker } = profileMessages;
  return (
    <PlaceholderPage title={picker.title}>
      {profiles.map(({ profileId, student }) => (
        <Button key={profileId} variant="outline" onClick={() => onOpen(profileId)}>
          {student.emoji} {student.name}
        </Button>
      ))}
      <Button variant="ghost" onClick={onAdd}>
        {picker.add}
      </Button>
    </PlaceholderPage>
  );
}
