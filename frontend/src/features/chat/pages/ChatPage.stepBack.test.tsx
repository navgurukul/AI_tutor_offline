// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { StrictMode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as sessionsApi from '../../../api/endpoints/sessions';
import * as profileStoreModule from '../../profiles/profileStore';
import type { UserProfile } from '../../profiles/profileTypes';
import * as chatStoreModule from '../chatStore';
import ChatPage from './ChatPage';

vi.mock('../../voice/useTranscriber', () => ({
  useTranscriber: () => ({
    status: 'idle',
    error: '',
    start: vi.fn(async () => undefined),
    stop: vi.fn(),
    cancel: vi.fn(),
    micElsewhere: false,
  }),
}));

const mockProfile: UserProfile = {
  id: 'profile-1',
  name: 'Asha',
  animalId: 'owl',
  classNum: 9,
  createdAt: 1000,
  interests: ['Space'],
  hobbies: [],
  favouriteGames: [],
  moviePreferences: [],
  explainStyle: 'short',
  onboarded: true,
  notes: [],
  privacy: {
    version: '2026-11-25-draft',
    choice: 'agreed',
    answeredAt: 1000,
  },
};

const rawSources = [
  {
    book_id: 'chem-12',
    subject: 'chemistry',
    grade: 12,
    title: 'Chemistry',
    chapter: '4',
    page_start: 20,
    page_end: 20,
    heading: 'Rates',
    library: 'curated' as const,
    distance: 0.1,
  },
];

const makeMultiTurnChat = (withTurn3 = false) => ({
  id: 'session-fold',
  profileId: 'profile-1',
  title: 'Combustion',
  titled: true,
  createdAt: 1000,
  updatedAt: withTurn3 ? 1005 : 1003,
  messages: [
    { id: 'm1', role: 'student' as const, text: 'What is combustion?', at: 1000 },
    {
      id: 'm2',
      turnId: 'turn-1',
      role: 'tutor' as const,
      text: 'Combustion is burning.\n\nPractice question: Does combustion need oxygen?',
      at: 1001,
    },
    { id: 'm3', role: 'student' as const, text: 'Give an example.', at: 1002 },
    {
      id: 'm4',
      turnId: 'turn-2',
      role: 'tutor' as const,
      text: 'Lighting a candle.\n\nPractice question: Is candle burning a fast reaction?',
      rawSources,
      model: 'openai_compat:deepseek-chat',
      at: 1003,
    },
    ...(withTurn3
      ? [
          { id: 'm5', role: 'student' as const, text: 'What is rusting?', at: 1004 },
          {
            id: 'm6',
            turnId: 'turn-3',
            role: 'tutor' as const,
            text: 'Rusting is slow oxidation.\n\nPractice question: Does rusting need water?',
            rawSources,
            model: 'openai_compat:deepseek-chat',
            at: 1005,
          },
        ]
      : []),
  ],
});

function mockStores(chat: ReturnType<typeof makeMultiTurnChat>, askMock: ReturnType<typeof vi.fn>) {
  vi.spyOn(chatStoreModule, 'useChatStore').mockReturnValue({
    chats: [chat],
    activeChatId: chat.id,
    activeChat: chat,
    isRestoringChat: false,
    phase: 'idle',
    thinking: null,
    error: null,
    speechNotice: null,
    online: { state: null, setEnabled: vi.fn() },
    retryAllowed: true,
    voiceSettings: { voiceOn: false, speed: 'normal' },
    speakingId: null,
    spokeToEnd: null,
    spokenWord: -1,
    openChat: vi.fn(),
    newChat: vi.fn(),
    ask: askMock as unknown as chatStoreModule.ChatStoreContextType['ask'],
    stop: vi.fn(),
    dismissError: vi.fn(),
    setVoiceSettings: vi.fn(),
    speak: vi.fn(),
    stopSpeaking: vi.fn(),
  });
  vi.spyOn(profileStoreModule, 'useProfileStore').mockReturnValue({
    profiles: [mockProfile],
    activeProfile: mockProfile,
    isLoading: false,
    setActiveProfile: vi.fn(),
    selectProfile: vi.fn(),
    addProfile: vi.fn(),
    saveAbout: vi.fn(),
    updateActive: vi.fn(),
    applyProfile: vi.fn(),
    replaceProfile: vi.fn(),
    removeProfile: vi.fn(),
    refreshProfiles: vi.fn(),
    hasProfiles: true,
  });
}

const page = () => (
  <StrictMode>
    <MemoryRouter initialEntries={['/chat']}>
      <ChatPage />
    </MemoryRouter>
  </StrictMode>
);

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('ChatPage practice card folding (#123)', () => {
  const setup = (
    chat: ReturnType<typeof makeMultiTurnChat>,
    askMock = vi.fn(async () => {}),
  ) => {
    vi.spyOn(sessionsApi, 'answerPractice').mockResolvedValue({
      right: true,
      answer: 'Yes, water and oxygen.',
      attempt_id: 'att-new',
    });
    vi.spyOn(sessionsApi, 'nextQuestions').mockResolvedValue({
      questions: ['Why does iron rust faster near the sea?'],
    });
    Element.prototype.scrollIntoView = vi.fn();
    mockStores(chat, askMock);
    return {
      askMock,
      view: render(page()),
    };
  };

  it('Flow A (typed): folds earlier reopened card, keeps its draft, and unfades the box after answering Card 3', async () => {
    vi.useFakeTimers();
    try {
      const { askMock, view } = setup(makeMultiTurnChat(false));

      fireEvent.click(screen.getByRole('button', { name: /Does combustion need oxygen\?/ }));
      fireEvent.change(screen.getAllByLabelText('Your answer')[0]!, { target: { value: 'needs O2' } });
      expect(screen.getAllByRole('group', { name: 'Your turn' })).toHaveLength(2);
      expect(view.container.querySelector('[class*="dockBody"]')?.className).toMatch(/quiet/);

      fireEvent.click(screen.getByRole('button', { name: /Type Your Question/ }));
      act(() => vi.advanceTimersByTime(400));
      const box = screen.getByRole('textbox', { name: 'Type your question' });
      fireEvent.change(box, { target: { value: 'What is rusting?' } });
      fireEvent.click(screen.getByRole('button', { name: 'Send' }));

      expect(askMock).toHaveBeenCalledWith('What is rusting?', 'text');
      expect(screen.queryByRole('group', { name: 'Your turn' })).toBeNull();
      expect(
        screen.getByRole('button', { name: /Does combustion need oxygen\?/ }).getAttribute('aria-expanded'),
      ).toBe('false');

      mockStores(makeMultiTurnChat(true), askMock);
      view.rerender(page());
      expect(view.container.querySelector('[class*="dock"]')?.className).toMatch(/quiet/);

      fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'yes' } });
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Submit answer' }));
      });

      expect(screen.getByRole('group', { name: 'Did you have it?' })).toBeTruthy();
      expect(view.container.querySelector('[class*="dock"]')?.className).not.toMatch(/quiet/);
      expect(screen.queryByText('Ask something new')).toBeNull();

      fireEvent.click(screen.getByRole('button', { name: /Does combustion need oxygen\?/ }));
      expect((screen.getAllByLabelText('Your answer')[0] as HTMLTextAreaElement).value).toBe('needs O2');
    } finally {
      vi.useRealTimers();
    }
  });

  it('Flow A (Ask next chip): folds earlier reopened card and restores mascot after answering Card 3', async () => {
    const { askMock, view } = setup(makeMultiTurnChat(false));

    await act(async () => {
      await Promise.resolve();
    });

    fireEvent.click(screen.getByRole('button', { name: /Does combustion need oxygen\?/ }));
    expect(screen.getAllByRole('group', { name: 'Your turn' })).toHaveLength(2);
    expect(view.container.querySelector('[class*="dockBody"]')?.className).toMatch(/quiet/);

    fireEvent.click(screen.getByRole('button', { name: /Why does iron rust faster near the sea\?/ }));

    expect(askMock).toHaveBeenCalledWith('Why does iron rust faster near the sea?', 'text', undefined);
    expect(screen.queryByRole('group', { name: 'Your turn' })).toBeNull();

    mockStores(makeMultiTurnChat(true), askMock);
    view.rerender(page());

    fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'yes' } });
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Submit answer' }));
    });

    expect(screen.getByRole('group', { name: 'Did you have it?' })).toBeTruthy();
    expect(view.container.querySelector('[class*="dockBody"]')?.className).not.toMatch(/quiet/);
    expect(screen.queryByText('Ask something new')).toBeNull();
  });

  it('Flow A (no new card): folds Card 1 when a typed new question receives a normal reply', async () => {
    vi.useFakeTimers();
    try {
      const chat1 = {
        id: 'session-single',
        profileId: 'profile-1',
        title: 'Photosynthesis',
        titled: true,
        createdAt: 1000,
        updatedAt: 1001,
        messages: [
          { id: 'm1', role: 'student' as const, text: 'Explain photosynthesis', at: 1000 },
          {
            id: 'm2',
            turnId: 'turn-1',
            role: 'tutor' as const,
            text: 'Plants absorb light.\n\nPractice question: Which pigment absorbs sunlight?',
            rawSources,
            model: 'openai_compat:deepseek-chat',
            at: 1001,
          },
        ],
      };
      const { askMock, view } = setup(chat1);
      expect(view.container.querySelector('[class*="dockBody"]')?.className).toMatch(/quiet/);

      fireEvent.click(screen.getByRole('button', { name: /Type Your Question/ }));
      act(() => vi.advanceTimersByTime(400));
      const box = screen.getByRole('textbox', { name: 'Type your question' });
      fireEvent.change(box, { target: { value: 'What is? Electric flux.' } });
      fireEvent.click(screen.getByRole('button', { name: 'Send' }));

      expect(askMock).toHaveBeenCalledWith('What is? Electric flux.', 'text');
      expect(screen.queryByRole('group', { name: 'Your turn' })).toBeNull();

      mockStores(
        {
          ...chat1,
          updatedAt: 1003,
          messages: [
            ...chat1.messages,
            { id: 'm3', role: 'student' as const, text: 'What is? Electric flux.', at: 1002 },
            {
              id: 'm4',
              turnId: 'turn-2',
              role: 'tutor' as const,
              text: 'Electric flux measures the electric field passing through a surface.',
              rawSources,
              model: 'openai_compat:deepseek-chat',
              at: 1003,
            },
          ],
        },
        askMock,
      );
      view.rerender(page());

      expect(screen.queryByRole('group', { name: 'Your turn' })).toBeNull();
      expect(
        screen.getByRole('button', { name: /Which pigment absorbs sunlight\?/ }).getAttribute('aria-expanded'),
      ).toBe('false');
      expect(view.container.querySelector('[class*="dock"]')?.className).not.toMatch(/quiet/);
      expect(screen.queryByText('Ask something new')).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it('Flow B: folds reopened Card 1 (preserving its draft) when answering Card 2, while Card 2 stays open with feedback', async () => {
    const { view } = setup(makeMultiTurnChat(false));

    // Reopen Card 1 without asking a new question, and leave a draft inside it.
    fireEvent.click(screen.getByRole('button', { name: /Does combustion need oxygen\?/ }));
    const inputs = screen.getAllByLabelText('Your answer') as HTMLTextAreaElement[];
    expect(inputs).toHaveLength(2);
    fireEvent.change(inputs[0]!, { target: { value: 'oxygen draft' } });
    expect(view.container.querySelector('[class*="dockBody"]')?.className).toMatch(/quiet/);

    // Answer Card 2 directly.
    fireEvent.change(inputs[1]!, { target: { value: 'yes, fast' } });
    await act(async () => {
      fireEvent.click(screen.getAllByRole('button', { name: 'Submit answer' })[1]!);
    });

    // Card 1 must fold; Card 2 must STAY open showing comparison answer & self-check buttons.
    expect(
      screen.getByRole('button', { name: /Does combustion need oxygen\?/ }).getAttribute('aria-expanded'),
    ).toBe('false');
    expect(screen.getAllByRole('group', { name: 'Your turn' })).toHaveLength(1);
    expect(screen.getByText('Yes, water and oxygen.')).toBeTruthy();
    expect(screen.getByRole('group', { name: 'Did you have it?' })).toBeTruthy();

    // Zero waiting cards: mascot rises and is not stuck quiet.
    expect(view.container.querySelector('[class*="dockBody"]')?.className).not.toMatch(/quiet/);
    expect(screen.queryByText('Ask something new')).toBeNull();

    // Draft in Card 1 is still preserved when reopened manually.
    fireEvent.click(screen.getByRole('button', { name: /Does combustion need oxygen\?/ }));
    expect((screen.getByLabelText('Your answer') as HTMLTextAreaElement).value).toBe('oxygen draft');
  });

  it('guardrail: starting the mascot mic folds an open card, clears waiting, and keeps its half-written draft', () => {
    const { view } = setup(makeMultiTurnChat(false));

    fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'yes, it is fast' } });
    expect(view.container.querySelector('[class*="dockBody"]')?.className).toMatch(/quiet/);

    fireEvent.click(screen.getByRole('button', { name: 'Speak your question' }));

    expect(screen.queryByRole('group', { name: 'Your turn' })).toBeNull();
    expect(view.container.querySelector('[class*="dockBody"]')?.className).not.toMatch(/quiet/);
    expect(screen.queryByText('Ask something new')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: /Is candle burning a fast reaction\?/ }));
    expect((screen.getByLabelText('Your answer') as HTMLTextAreaElement).value).toBe('yes, it is fast');
  });
});
