// @vitest-environment jsdom
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Profile } from '../../../api/types';
import { POLICY_VERSION } from '../../privacy/policy';
import type { CreateProfileInput, UserProfile } from '../profileTypes';
import CreateProfilePage from './CreateProfilePage';

// The privacy rules of making a profile (#73): what "Let me explore first", Skip and Start
// Learning save, read from what the page asks the store and the backend to save.

const PROFILE_ID = 'e4b7c2a19f3d4e6b8a0c5d7f9e1b3a26';

const addProfile = vi.fn(
  async (input: CreateProfileInput) => ({ id: PROFILE_ID, name: input.name }) as UserProfile,
);
const replaceProfile = vi.fn();

vi.mock('../profileStore', () => ({
  useProfileStore: () => ({ profiles: [], addProfile, replaceProfile }),
}));

// The backend's copy of the profile after the privacy answer is saved.
const answerPrivacy = vi.fn(
  async (_id: string, body: { version: string; choice: 'agreed' | 'skipped' }) =>
    ({
      profile_id: PROFILE_ID,
      name: 'Asha',
      class_level: 9,
      avatar: 'penguin',
      interests: [],
      explain_style: null,
      onboarded_at: null,
      notes: [],
      created_at: '2026-12-10T00:00:00Z',
      updated_at: '2026-12-10T00:00:00Z',
      privacy: { ...body, answered_at: '2026-12-10T00:00:00Z' },
    }) as unknown as Profile,
);

vi.mock('../../../api/endpoints/privacy', () => ({
  answerPrivacy: (id: string, body: { version: string; choice: 'agreed' | 'skipped' }) =>
    answerPrivacy(id, body),
}));

// The mascot's spoken prompts: no audio in a test.
vi.mock('../../../shared/hooks/useSay', () => ({
  useSay: () => () => {},
  default: () => () => {},
}));

beforeAll(() => {
  // The mascot's sink measures the step as it changes size; jsdom has no ResizeObserver.
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

beforeEach(() => {
  addProfile.mockClear();
  replaceProfile.mockClear();
  answerPrivacy.mockClear();
});

afterEach(cleanup);

const NOTHING_TOLD = {
  interests: [],
  hobbies: [],
  favouriteGames: [],
  moviePreferences: [],
  explainStyle: null,
};

/** Through avatar, name and class to "Before We Start". */
async function toPrivacyStep() {
  const user = userEvent.setup();
  render(
    <MemoryRouter>
      <CreateProfilePage />
    </MemoryRouter>,
  );
  const next = () => screen.getByRole('button', { name: /next/i });

  await user.click(within(screen.getByRole('group', { name: 'Avatars' })).getAllByRole('button')[0]!);
  await user.click(next());
  // Picking the avatar filled in a name.
  await waitFor(() => expect(enabled(next())).toBe(true));
  await user.click(next());
  await user.click(screen.getByRole('button', { name: 'Class 9' }));
  await user.click(next());
  expect(screen.getByRole('heading', { name: 'Before We Start' })).toBeTruthy();
  return user;
}

/** On "Tell Me About You": a style and one of each kind of thing they enjoy. */
async function pickSome(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: /step by step/i }));
  await user.click(screen.getByRole('button', { name: /space/i }));
  await user.click(screen.getByRole('button', { name: /drawing/i }));
  await user.click(screen.getByRole('button', { name: /cricket/i }));
  await user.click(screen.getByRole('button', { name: /comedy/i }));
}

const enabled = (button: HTMLElement) => !(button as HTMLButtonElement).disabled;

const saved = () => addProfile.mock.calls[0]?.[0];

describe('making a profile keeps out what the student skips or explores past (#73)', () => {
  it('"Let me explore first" makes the profile at once, with nothing about them', async () => {
    const user = await toPrivacyStep();

    await user.click(screen.getByRole('button', { name: /let me explore first/i }));

    await waitFor(() => expect(answerPrivacy).toHaveBeenCalled());
    expect(addProfile).toHaveBeenCalledTimes(1);
    expect(saved()).toMatchObject({ classNum: 9, ...NOTHING_TOLD });
    expect(answerPrivacy).toHaveBeenCalledWith(PROFILE_ID, {
      version: POLICY_VERSION,
      choice: 'skipped',
    });
    // "Tell Me About You" was never shown.
    expect(screen.queryByRole('heading', { name: 'Tell Me About You' })).toBeNull();
  });

  it('"Let me explore first" saves none of what was picked before going back (#32)', async () => {
    const user = await toPrivacyStep();
    await user.click(screen.getByRole('button', { name: /i’m in/i }));
    await pickSome(user);

    await user.click(screen.getByRole('button', { name: 'Back' }));
    expect(screen.getByRole('heading', { name: 'Before We Start' })).toBeTruthy();
    await user.click(screen.getByRole('button', { name: /let me explore first/i }));

    await waitFor(() => expect(answerPrivacy).toHaveBeenCalled());
    expect(saved()).toMatchObject(NOTHING_TOLD);
    expect(answerPrivacy).toHaveBeenCalledWith(PROFILE_ID, {
      version: POLICY_VERSION,
      choice: 'skipped',
    });
  });

  it('Skip on "Tell Me About You" saves "I\'m in" but none of what was picked', async () => {
    const user = await toPrivacyStep();
    await user.click(screen.getByRole('button', { name: /i’m in/i }));
    await pickSome(user);

    await user.click(screen.getByRole('button', { name: 'Skip' }));

    await waitFor(() => expect(answerPrivacy).toHaveBeenCalled());
    expect(saved()).toMatchObject(NOTHING_TOLD);
    expect(answerPrivacy).toHaveBeenCalledWith(PROFILE_ID, {
      version: POLICY_VERSION,
      choice: 'agreed',
    });
  });

  it('Start Learning is disabled until something is picked, then saves what was picked', async () => {
    const user = await toPrivacyStep();
    await user.click(screen.getByRole('button', { name: /i’m in/i }));
    const start = () => screen.getByRole('button', { name: /start learning/i });

    expect(enabled(start())).toBe(false);
    // A style picked and picked again is nothing picked.
    await user.click(screen.getByRole('button', { name: /short and quick/i }));
    expect(enabled(start())).toBe(true);
    await user.click(screen.getByRole('button', { name: /short and quick/i }));
    expect(enabled(start())).toBe(false);

    await pickSome(user);
    expect(enabled(start())).toBe(true);
    await user.click(start());

    await waitFor(() => expect(answerPrivacy).toHaveBeenCalled());
    expect(saved()).toMatchObject({
      interests: ['space'],
      hobbies: ['drawing'],
      favouriteGames: ['cricket'],
      moviePreferences: ['comedy'],
      explainStyle: 'steps',
    });
    expect(answerPrivacy).toHaveBeenCalledWith(PROFILE_ID, {
      version: POLICY_VERSION,
      choice: 'agreed',
    });
  });

  it('"I\'m In" goes straight to "Tell Me About You", with nothing picked beforehand', async () => {
    const user = await toPrivacyStep();

    await user.click(screen.getByRole('button', { name: /i’m in/i }));

    expect(screen.getByRole('heading', { name: 'Tell Me About You' })).toBeTruthy();
    // Nothing is saved yet: the profile is made from this step.
    expect(addProfile).not.toHaveBeenCalled();
    expect(answerPrivacy).not.toHaveBeenCalled();
    const styles = within(screen.getByRole('group', { name: 'How you like things explained' }));
    expect(styles.getByRole('button', { name: /short and quick/i }).getAttribute('aria-pressed')).toBe('false');
    expect(styles.getByRole('button', { name: /step by step/i }).getAttribute('aria-pressed')).toBe('false');
    for (const name of ['Interests', 'Hobbies', 'Favourite Games', 'Movie Preferences']) {
      const group = within(screen.getByRole('group', { name }));
      expect(group.queryAllByRole('button', { pressed: true })).toEqual([]);
    }
  });
});
