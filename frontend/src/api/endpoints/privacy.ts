import { send } from '../http';
import type { Profile, PrivacyAnswer } from '../types';

/** Records the privacy policy version the student was shown and their choice. */
export async function answerPrivacy(profileId: string, body: PrivacyAnswer): Promise<Profile> {
  const response = await send(`/api/v2/profiles/${profileId}/privacy`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(body),
  });
  return (await response.json()) as Profile;
}
