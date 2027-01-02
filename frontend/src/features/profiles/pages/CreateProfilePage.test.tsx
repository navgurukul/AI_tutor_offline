// @vitest-environment jsdom
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Profile } from '../../../api/types';
import { POLICY_VERSION } from '../../privacy/policy';
import type { CreateProfileInput, UserProfile } from '../profileTypes';
import CreateProfilePage from './CreateProfilePage';
import styles from './CreateProfilePage.module.css';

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

const observed: Element[] = [];
const resizeCallbacks: ResizeObserverCallback[] = [];

beforeAll(() => {
  // The mascot's sink measures the step as it changes size; jsdom has no ResizeObserver.
  globalThis.ResizeObserver = class {
    callback: ResizeObserverCallback;
    constructor(callback: ResizeObserverCallback) {
      this.callback = callback;
      resizeCallbacks.push(callback);
    }
    observe(target: Element) {
      observed.push(target);
    }
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

beforeEach(() => {
  addProfile.mockClear();
  replaceProfile.mockClear();
  answerPrivacy.mockClear();
  observed.length = 0;
  resizeCallbacks.length = 0;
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

describe('mascot clears Next across Steps 1–3 (#181)', () => {
  it('uses dynamic --mascot-sink on Steps 1, 2, and 3 without the hardcoded 18% avatar drop', async () => {
    const user = userEvent.setup();
    const originalHeight = window.innerHeight;
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 640 });

    // Stub layout boxes so useMascotSink computes exact clearances in jsdom.
    const offsetHeightSpy = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function (this: HTMLElement) {
      return this.classList.contains(styles.mascotStage!) ? 214 : 0;
    });
    const offsetTopSpy = vi.spyOn(HTMLElement.prototype, 'offsetTop', 'get').mockImplementation(function (this: HTMLElement) {
      // Seated avatar sits ~54px above the mascot stage top at 1366×640.
      return this.classList.contains(styles.seatedHead!) ? -54 : 0;
    });
    const rectSpy = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      if (this.classList.contains(styles.stepColumn!)) {
        return { bottom: 480, top: 160, left: 0, right: 0, width: 0, height: 320, x: 0, y: 160, toJSON: () => ({}) };
      }
      if (this.classList.contains(styles.nameStep!)) {
        return { bottom: 440, top: 200, left: 0, right: 0, width: 0, height: 240, x: 0, y: 200, toJSON: () => ({}) };
      }
      if (this.classList.contains(styles.classStep!)) {
        return { bottom: 420, top: 200, left: 0, right: 0, width: 0, height: 220, x: 0, y: 200, toJSON: () => ({}) };
      }
      return { bottom: 0, top: 0, left: 0, right: 0, width: 0, height: 0, x: 0, y: 0, toJSON: () => ({}) };
    });

    try {
      const { container } = render(
        <MemoryRouter>
          <CreateProfilePage />
        </MemoryRouter>,
      );

      const main = () => container.querySelector('main') as HTMLElement;
      const mascotStage = () => container.querySelector(`.${styles.mascotStage!}`) as HTMLElement;
      const sinkPx = () => main().style.getPropertyValue('--mascot-sink');
      const next = () => screen.getByRole('button', { name: /next/i });

      // Step 1: dynamic sink (stageTop = 640 - 214 = 426; need = 480 + 24 - 426 = 78px), no hardcoded drop class.
      expect(mascotStage().classList.contains(styles.mascotSunk!)).toBe(true);
      expect(mascotStage().classList.contains(styles.mascotDown!)).toBe(false);
      expect(sinkPx()).toBe('78px');
      // Both step box and mascot stage are observed so resize/zoom/fit changes re-measure.
      expect(observed).toContain(mascotStage());
      expect(observed.some((el) => el.classList.contains(styles.stepColumn!))).toBe(true);

      // Step 1 -> pick avatar -> Step 2 (seated head offsetTop = -54 => top = 372; need = 440 + 24 - 372 = 92px).
      await user.click(within(screen.getByRole('group', { name: 'Avatars' })).getAllByRole('button')[0]!);
      await user.click(next());
      expect(screen.getByRole('heading', { name: 'Pick a Name' })).toBeTruthy();
      expect(mascotStage().classList.contains(styles.mascotSunk!)).toBe(true);
      expect(sinkPx()).toBe('92px');

      // Step 2 -> Step 3 (seated head offsetTop = -54 => top = 372; need = 420 + 24 - 372 = 72px).
      await waitFor(() => expect(enabled(next())).toBe(true));
      await user.click(next());
      expect(screen.getByRole('heading', { name: 'Pick Your Class' })).toBeTruthy();
      expect(mascotStage().classList.contains(styles.mascotSunk!)).toBe(true);
      expect(sinkPx()).toBe('72px');

      // Picking a class keeps the mascot sunk clear of Next.
      await user.click(screen.getByRole('button', { name: 'Class 9' }));
      expect(sinkPx()).toBe('72px');

      // Re-measuring on resize updates --mascot-sink cleanly.
      act(() => {
        Object.defineProperty(window, 'innerHeight', { configurable: true, value: 600 });
        window.dispatchEvent(new Event('resize'));
      });
      // stageTop = 600 - 214 = 386; top = 386 - 54 = 332; need = 420 + 24 - 332 = 112px (clamped to lowest = Math.round(214 * (1 - 205 / 428)) = 111px).
      expect(sinkPx()).toBe('111px');
    } finally {
      offsetHeightSpy.mockRestore();
      offsetTopSpy.mockRestore();
      rectSpy.mockRestore();
      Object.defineProperty(window, 'innerHeight', { configurable: true, value: originalHeight });
    }
  });

  it('layers the step form above a non-interactive mascot and allows scrolling on short screens', () => {
    const cssPath = resolve(dirname(fileURLToPath(import.meta.url)), 'CreateProfilePage.module.css');
    const css = readFileSync(cssPath, 'utf8');

    expect(css).not.toContain('.mascotDown');
    expect(css).toMatch(/\.form\s*\{[^}]*position:\s*relative;[^}]*z-index:\s*3;/s);
    expect(css).toMatch(/\.form\s*\{[^}]*overflow-y:\s*auto;/s);
    expect(css).toMatch(/\.mascotStage\s*\{[^}]*pointer-events:\s*none;[^}]*z-index:\s*2;/s);
  });
});

describe('speech bubble moves down with the mascot (#187)', () => {
  it('exposes --mascot-sink on <main> alongside --stage-fit on Pick Your Class and leaves Step 1 bubble fixed', async () => {
    const user = userEvent.setup();
    const originalHeight = window.innerHeight;
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 560 });

    const offsetHeightSpy = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function (this: HTMLElement) {
      return this.classList.contains(styles.mascotStage!) ? 193 : 0;
    });
    const offsetTopSpy = vi.spyOn(HTMLElement.prototype, 'offsetTop', 'get').mockImplementation(function (this: HTMLElement) {
      return this.classList.contains(styles.seatedHead!) ? -49 : 0;
    });
    const rectSpy = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      if (this.classList.contains(styles.stepColumn!)) {
        return { bottom: 420, top: 140, left: 0, right: 0, width: 0, height: 280, x: 0, y: 140, toJSON: () => ({}) };
      }
      if (this.classList.contains(styles.classStep!)) {
        return { bottom: 390, top: 180, left: 0, right: 0, width: 0, height: 210, x: 0, y: 180, toJSON: () => ({}) };
      }
      return { bottom: 180, top: 100, left: 200, right: 300, width: 100, height: 80, x: 200, y: 100, toJSON: () => ({}) };
    });

    try {
      const { container } = render(
        <MemoryRouter>
          <CreateProfilePage />
        </MemoryRouter>,
      );

      const main = container.querySelector('main') as HTMLElement;
      const next = () => screen.getByRole('button', { name: /next/i });

      // Step 1: non-zero --mascot-sink on <main>, but avatar bubble stays fixed above the picked avatar.
      expect(main.style.getPropertyValue('--stage-fit')).not.toBe('');
      expect(main.style.getPropertyValue('--mascot-sink')).toBe('77px');
      await user.click(within(screen.getByRole('group', { name: 'Avatars' })).getAllByRole('button')[0]!);
      const step1Bubble = screen.getByRole('status');
      expect(step1Bubble.style.position).toBe('fixed');
      expect(step1Bubble.style.bottom).toBe('auto');
      expect(step1Bubble.style.top).toBe('76px');

      // Advance to Pick Your Class (short 560px viewport).
      await user.click(next());
      await waitFor(() => expect(enabled(next())).toBe(true));
      await user.click(next());
      expect(screen.getByRole('heading', { name: 'Pick Your Class' })).toBeTruthy();

      // stageTop = 560 - 193 = 367; top = 367 - 49 = 318; need = 390 + 24 - 318 = 96px.
      expect(main.style.getPropertyValue('--mascot-sink')).toBe('96px');
      await user.click(screen.getByRole('button', { name: 'Class 8' }));
      const classBubble = screen.getByRole('status');
      expect(classBubble.textContent).toBe('Class 8, I’m ready!');
      expect(classBubble.style.bottom).toBe('');

      // Tall viewport: --mascot-sink drops to 0px so .bubble stays at its original height.
      act(() => {
        Object.defineProperty(window, 'innerHeight', { configurable: true, value: 900 });
        window.dispatchEvent(new Event('resize'));
      });
      expect(main.style.getPropertyValue('--mascot-sink')).toBe('0px');
    } finally {
      offsetHeightSpy.mockRestore();
      offsetTopSpy.mockRestore();
      rectSpy.mockRestore();
      Object.defineProperty(window, 'innerHeight', { configurable: true, value: originalHeight });
    }
  });

  it('tracks --mascot-sink and matches the mascot settle transition in .bubble CSS', () => {
    const cssPath = resolve(dirname(fileURLToPath(import.meta.url)), 'CreateProfilePage.module.css');
    const css = readFileSync(cssPath, 'utf8');

    expect(css).toMatch(
      /\.bubble\s*\{[^}]*bottom:\s*calc\(246px \* var\(--stage-fit, 1\) - var\(--mascot-sink, 0px\)\);/s,
    );
    expect(css).toMatch(
      /\.bubble\s*\{[^}]*transition:\s*bottom 650ms var\(--settle, cubic-bezier\(0\.2, 0\.9, 0\.3, 1\)\);/s,
    );
  });
});
