import { answerPrivacy } from '../../api/endpoints/privacy';
import { asksForPreferences } from '../chat/components/PreferencesNudge';
import { toUserProfile } from '../profiles/profileApi';
import type { UserProfile } from '../profiles/profileTypes';
import { POLICY_VERSION } from './policy';

/** The chat's route state that opens My Preferences as the chat appears. */
export const OPEN_ABOUT_ME = { open: 'aboutMe' } as const;

/** True when the chat was opened to ask the student about themselves (`OPEN_ABOUT_ME`). */
export function opensAboutMe(state: unknown): boolean {
  return (state as { open?: unknown } | null)?.open === OPEN_ABOUT_ME.open;
}

/** Turns the student's privacy choice round, from the Privacy page. `askAboutMe` is true when
 * they now said "I'm in" but have told the tutor nothing about themselves: the first chat that
 * asked is over, so they are asked in My Preferences (#34). */
export async function switchChoice(
  profile: UserProfile,
  answer: typeof answerPrivacy = answerPrivacy,
): Promise<{ profile: UserProfile; askAboutMe: boolean }> {
  const choice = profile.privacy?.choice === 'agreed' ? 'skipped' : 'agreed';
  const saved = toUserProfile(await answer(profile.id, { version: POLICY_VERSION, choice }));
  return { profile: saved, askAboutMe: asksForPreferences(saved) };
}
