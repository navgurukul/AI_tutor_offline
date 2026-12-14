import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import type { Profile } from '../../api/types';
import { ProfileProvider } from '../profiles/profileStore';
import type { UserProfile } from '../profiles/profileTypes';
import BeforeWeStart from './BeforeWeStart';
import PrivacyChoices from './PrivacyChoices';
import { needsPrivacyAnswer, POLICY_TEXT, POLICY_VERSION } from './policy';
import { OPEN_ABOUT_ME, opensAboutMe, switchChoice } from './switchChoice';

const ASHA: UserProfile = {
  id: 'e4b7c2a19f3d4e6b8a0c5d7f9e1b3a26',
  name: 'Lucky Penguin',
  animalId: 'penguin',
  classNum: 9,
  createdAt: 0,
  interests: [],
  hobbies: [],
  favouriteGames: [],
  moviePreferences: [],
  explainStyle: null,
  onboarded: false,
  notes: [],
  privacy: null,
};

const render = (profile: UserProfile) =>
  renderToStaticMarkup(
    <ProfileProvider>
      <BeforeWeStart profile={profile} />
    </ProfileProvider>,
  );

describe('privacy policy', () => {
  it('names the version the app checks, so the two stay in step', () => {
    expect(POLICY_TEXT).toContain(`Version ${POLICY_VERSION}`);
  });

  it('says plainly that online questions go to DeepSeek in China', () => {
    expect(POLICY_TEXT).toContain('DeepSeek');
    expect(POLICY_TEXT).toContain("People's Republic of China");
    expect(POLICY_TEXT).toContain('data@navgurukul.org');
  });

  it('is asked for when never answered, or answered for another version', () => {
    expect(needsPrivacyAnswer(null)).toBe(true);
    expect(needsPrivacyAnswer({ version: 'older' })).toBe(true);
    expect(needsPrivacyAnswer({ version: POLICY_VERSION })).toBe(false);
  });
});

describe('BeforeWeStart', () => {
  it('shows the points and both choices before the first chat', () => {
    const html = render(ASHA);

    expect(html).toContain('Before We Start');
    expect(html).toContain('Even better answers when you’re online');
    // Encouraging, and still plain about where online questions go.
    expect(html).toContain('DeepSeek’s computers are in China');
    expect(html).toContain('What would you like to do?');
    expect(html).toContain('I’m In');
    expect(html).toContain('Let Me Explore First');
    expect(html).toContain('Read Full Policy');
  });

  it('offers the same choice, in the same words, as a profile is made (#49)', () => {
    // Every new student sees the profile's step 4; "Before we start" only older profiles.
    const step = renderToStaticMarkup(<PrivacyChoices onPick={() => {}} />);
    const gate = render(ASHA);

    for (const words of [
      'What would you like to do?',
      'I’m In',
      'Let Me Explore First',
      'Exploring first? You can ask me anything, and tell me about yourself later from Account &amp; Privacy.',
    ]) {
      expect(step).toContain(words);
      expect(gate).toContain(words);
    }
    expect(step).not.toContain('Skip the personal questions');
    expect(step).not.toContain('Okay, ask me');
  });

  it('says the promise changed when an older version was answered', () => {
    const html = render({
      ...ASHA,
      privacy: { version: 'older', choice: 'agreed', answeredAt: 0 },
    });

    expect(html).toContain('Our Privacy Promise Has Changed');
  });
});

// The backend's copy of a profile after the privacy answer is saved.
const saved = (choice: 'agreed' | 'skipped', told: { interests?: string[]; explain_style?: 'steps' } = {}) =>
  ({
    profile_id: ASHA.id,
    name: ASHA.name,
    class_level: 9,
    avatar: 'penguin',
    interests: told.interests ?? [],
    explain_style: told.explain_style ?? null,
    onboarded_at: '2026-12-01T00:00:00Z',
    notes: [],
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-09T00:00:00Z',
    privacy: { version: POLICY_VERSION, choice, answered_at: '2026-12-09T00:00:00Z' },
  }) as unknown as Profile;

describe('switching the choice on the Privacy page (#34)', () => {
  const skipped = { ...ASHA, onboarded: true, privacy: { version: POLICY_VERSION, choice: 'skipped' as const, answeredAt: 0 } };

  it("asks what they enjoy after switching to I'm in with nothing told, even when onboarded", async () => {
    const answer = vi.fn(async () => saved('agreed'));
    const switched = await switchChoice(skipped, answer);
    expect(answer).toHaveBeenCalledWith(ASHA.id, { version: POLICY_VERSION, choice: 'agreed' });
    expect(switched.profile.privacy?.choice).toBe('agreed');
    expect(switched.askAboutMe).toBe(true);
  });

  it('does not ask again a student who already told the tutor about themselves', async () => {
    const answer = vi.fn(async () => saved('agreed', { interests: ['cricket'], explain_style: 'steps' }));
    expect((await switchChoice(skipped, answer)).askAboutMe).toBe(false);
  });

  it('does not ask when switching to skip', async () => {
    const agreed = { ...skipped, privacy: { ...skipped.privacy, choice: 'agreed' as const } };
    const answer = vi.fn(async () => saved('skipped'));
    const switched = await switchChoice(agreed, answer);
    expect(answer).toHaveBeenCalledWith(ASHA.id, { version: POLICY_VERSION, choice: 'skipped' });
    expect(switched.askAboutMe).toBe(false);
  });

  it('opens My Preferences only for its own route state', () => {
    expect(opensAboutMe(OPEN_ABOUT_ME)).toBe(true);
    expect(opensAboutMe({ arrive: 'onboarding' })).toBe(false);
    expect(opensAboutMe(null)).toBe(false);
  });
});
