import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { PrivacyChoices } from '../profiles/pages/CreateProfilePage';
import { ProfileProvider } from '../profiles/profileStore';
import type { UserProfile } from '../profiles/profileTypes';
import BeforeWeStart from './BeforeWeStart';
import { needsPrivacyAnswer, POLICY_TEXT, POLICY_VERSION } from './policy';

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

    expect(html).toContain('Before we start');
    expect(html).toContain('Even better answers when you’re online');
    // Encouraging, and still plain about where online questions go.
    expect(html).toContain('DeepSeek’s computers are in China');
    expect(html).toContain('I’m in');
    expect(html).toContain('Let me explore first');
    expect(html).toContain('Read the full policy');
  });

  it('offers the same choice, in the same words, as a profile is made (#49)', () => {
    // Every new student sees the profile's step 4; "Before we start" only older profiles.
    const step = renderToStaticMarkup(<PrivacyChoices value={null} onPick={() => {}} />);
    const gate = render(ASHA);

    for (const words of [
      'I’m in',
      'Let me explore first',
      'Exploring first? You can still ask me anything, and tell me about yourself later',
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

    expect(html).toContain('Our privacy promise has changed');
  });
});
