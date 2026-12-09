import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as sessionsApi from '../../../api/endpoints/sessions';
import * as practiceCardModule from '../../practice/PracticeCard';
import * as profileStoreModule from '../../profiles/profileStore';
import type { UserProfile } from '../../profiles/profileTypes';
import * as chatStoreModule from '../chatStore';
import ChatPage from './ChatPage';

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

function mockChatStore(overrides: Partial<chatStoreModule.ChatStoreContextType> = {}) {
  vi.spyOn(chatStoreModule, 'useChatStore').mockReturnValue({
    chats: [],
    activeChatId: null,
    activeChat: null,
    phase: 'idle',
    thinking: null,
    error: null,
    speechNotice: null,
    online: { state: null, setEnabled: vi.fn() },
    retryAllowed: true,
    voiceSettings: { voiceOn: false, speed: 'normal' },
    speakingId: null,
    spokenWord: -1,
    openChat: vi.fn(),
    newChat: vi.fn(),
    ask: vi.fn(),
    stop: vi.fn(),
    dismissError: vi.fn(),
    setVoiceSettings: vi.fn(),
    speak: vi.fn(),
    stopSpeaking: vi.fn(),
    ...overrides,
  });
}

function mockProfileStore(overrides: Partial<profileStoreModule.ProfileStoreContextType>) {
  vi.spyOn(profileStoreModule, 'useProfileStore').mockReturnValue({
    profiles: [],
    activeProfile: null,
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
    hasProfiles: false,
    ...overrides,
  });
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('ChatPage layout and practice card', () => {
  it('renders quick-action chips above Hear Again and YOUR TURN when rawSources and practice exist', () => {
    const bookChat = {
      id: 'session-book',
      profileId: 'profile-1',
      title: 'Fast and slow reactions',
      titled: true,
      messages: [
        { id: 'm1', role: 'student' as const, text: 'Classify fast and slow reactions.', at: 1000 },
        {
          id: 'm2',
          turnId: 'turn-1',
          role: 'tutor' as const,
          text: 'Fast reactions happen quickly.\n\nPractice question: Is burning a matchstick fast?',
          source: { label: 'NCERT · Class 12 Chemistry · p. 20', detail: 'Chemistry · p. 20' },
          rawSources: [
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
          ],
          model: 'openai_compat:deepseek-chat',
          at: 1001,
        },
      ],
      createdAt: 1000,
      updatedAt: 1001,
    };

    mockChatStore({
      chats: [bookChat],
      activeChatId: 'session-book',
      activeChat: bookChat,
    });
    mockProfileStore({
      activeProfile: mockProfile,
      profiles: [mockProfile],
      hasProfiles: true,
    });

    const html = renderToStaticMarkup(
      <MemoryRouter initialEntries={['/chat']}>
        <ChatPage />
      </MemoryRouter>,
    );

    const metaIdx = html.indexOf('AnsweredBy');
    const hearIdx = html.indexOf('Hear Again');
    const simplerIdx = html.indexOf('Make It Simpler');
    const learnIdx = html.indexOf('LearnActions');
    const yourTurnIdx = html.indexOf('Your turn');

    expect(metaIdx).toBeGreaterThan(-1);
    expect(hearIdx).toBeGreaterThan(metaIdx);
    expect(simplerIdx).toBeGreaterThan(hearIdx);
    expect(learnIdx).toBeGreaterThan(simplerIdx);
    expect(yourTurnIdx).toBeGreaterThan(learnIdx);
  });

  it('keeps earlier YOUR TURN cards mounted and collapsed while keeping the latest turn expanded', () => {
    const multiTurnChat = {
      id: 'session-multi',
      profileId: 'profile-1',
      title: 'Reactions',
      titled: true,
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
          at: 1003,
        },
      ],
      createdAt: 1000,
      updatedAt: 1003,
    };

    mockChatStore({
      chats: [multiTurnChat],
      activeChatId: 'session-multi',
      activeChat: multiTurnChat,
    });
    mockProfileStore({
      activeProfile: mockProfile,
      profiles: [mockProfile],
      hasProfiles: true,
    });

    const html = renderToStaticMarkup(
      <MemoryRouter initialEntries={['/chat']}>
        <ChatPage />
      </MemoryRouter>,
    );

    // Earlier turn's practice card is mounted in collapsed form
    expect(html).toContain('aria-expanded="false"');
    expect(html).toContain('Does combustion need oxygen?');
    // Latest turn's practice card is mounted in expanded form
    expect(html).toContain('aria-expanded="true"');
    expect(html).toContain('Is candle burning a fast reaction?');
    expect(html).toContain('Type or say your answer');
  });

  it('passes answered turnId to ask on fallback and saves self-check against that attempt', async () => {
    const askMock = vi.fn(async () => {});
    const answerPracticeMock = vi
      .spyOn(sessionsApi, 'answerPractice')
      .mockResolvedValue({ right: false, answer: null, attempt_id: 'attempt-turn-1' });
    const selfCheckMock = vi.spyOn(sessionsApi, 'selfCheckPractice').mockResolvedValue();

    const capturedCards: Array<{
      question: string;
      onAnswer: (reply: string) => Promise<unknown>;
      onExplain: (reply: string, attemptId: string | null) => void;
      onSelfCheck: (attemptId: string, gotIt: boolean) => void;
    }> = [];
    const RealPracticeCard = practiceCardModule.default;
    vi.spyOn(practiceCardModule, 'default').mockImplementation((props) => {
      capturedCards.push({
        question: props.question,
        onAnswer: props.onAnswer,
        onExplain: props.onExplain,
        onSelfCheck: props.onSelfCheck,
      });
      return <RealPracticeCard {...props} />;
    });

    const multiTurnChat = {
      id: 'session-multi',
      profileId: 'profile-1',
      title: 'Combustion and reactions',
      titled: true,
      messages: [
        { id: 'm1', role: 'student' as const, text: 'What is combustion?', at: 1000 },
        {
          id: 'm2',
          turnId: 'turn-1',
          role: 'tutor' as const,
          text: 'Combustion is burning.\n\nPractice question: Does combustion need oxygen?',
          at: 1001,
        },
        { id: 'm3', role: 'student' as const, text: 'Give a daily life example.', at: 1002 },
        {
          id: 'm4',
          turnId: 'turn-2',
          role: 'tutor' as const,
          text: 'A stove flame is an everyday example of combustion.',
          at: 1003,
        },
        { id: 'm5', role: 'student' as const, text: 'What is a fast reaction?', at: 1004 },
        {
          id: 'm6',
          turnId: 'turn-3',
          role: 'tutor' as const,
          text: 'Lighting a candle.\n\nPractice question: Is candle burning a fast reaction?',
          at: 1005,
        },
      ],
      createdAt: 1000,
      updatedAt: 1005,
    };

    mockChatStore({
      chats: [multiTurnChat],
      activeChatId: 'session-multi',
      activeChat: multiTurnChat,
      ask: askMock,
    });
    mockProfileStore({
      activeProfile: mockProfile,
      profiles: [mockProfile],
      hasProfiles: true,
    });

    renderToStaticMarkup(
      <MemoryRouter initialEntries={['/chat']}>
        <ChatPage />
      </MemoryRouter>,
    );

    const turn1Card = capturedCards.find((c) => c.question === 'Does combustion need oxygen?');
    expect(turn1Card).toBeDefined();

    await turn1Card!.onAnswer('yes');
    expect(answerPracticeMock).toHaveBeenCalledWith(
      'profile-1',
      'session-multi',
      'turn-1',
      'Does combustion need oxygen?',
      'yes',
    );

    turn1Card!.onExplain('yes', 'attempt-turn-1');
    expect(askMock).toHaveBeenCalledWith('My answer: yes', 'text', {
      keepPages: true,
      practiceAnswer: true,
      practiceTurnId: 'turn-1',
    });

    turn1Card!.onSelfCheck('attempt-turn-1', true);
    expect(selfCheckMock).toHaveBeenCalledWith('profile-1', 'attempt-turn-1', true);
  });

  it('renders streaming and completed practice explanations inline inside the PracticeCard without bottom bubbles', () => {
    const streamingHtml = renderToStaticMarkup(
      <practiceCardModule.default
        question="Does combustion need oxygen?"
        explanation={{ reply: 'yes', text: '', streaming: true }}
        onAnswer={async () => ({ right: false, answer: null, attempt_id: null })}
        onExplain={vi.fn()}
        onSelfCheck={vi.fn()}
        onHint={async () => ({ hint: null, source: null })}
      />,
    );
    expect(streamingHtml).toContain('Your answer:');
    expect(streamingHtml).toContain('yes');
    expect(streamingHtml).toContain('Your answer is saved. Writing the right answer here...');

    const completedChat = {
      id: 'session-inline',
      profileId: 'profile-1',
      title: 'Combustion',
      titled: true,
      messages: [
        { id: 'm1', role: 'student' as const, text: 'What is combustion?', at: 1000 },
        {
          id: 'm2',
          turnId: 'turn-1',
          role: 'tutor' as const,
          text: 'Combustion is burning.\n\nPractice question: Does combustion need oxygen?',
          practiceAttempt: { attemptId: 'attempt-turn-1', selfCheck: null },
          at: 1001,
        },
        {
          id: 'm3',
          role: 'student' as const,
          text: 'My answer: yes',
          practiceTurnId: 'turn-1',
          at: 1002,
        },
        {
          id: 'm4',
          turnId: 'turn-2',
          role: 'tutor' as const,
          text: 'Yes, oxygen supports combustion.',
          practiceTurnId: 'turn-1',
          at: 1003,
        },
      ],
      createdAt: 1000,
      updatedAt: 1003,
    };

    mockChatStore({
      chats: [completedChat],
      activeChatId: 'session-inline',
      activeChat: completedChat,
    });
    mockProfileStore({
      activeProfile: mockProfile,
      profiles: [mockProfile],
      hasProfiles: true,
    });

    const html = renderToStaticMarkup(
      <MemoryRouter initialEntries={['/chat']}>
        <ChatPage />
      </MemoryRouter>,
    );

    const plainText = html.replace(/<[^>]+>/g, '').replace(/\s+/g, ' ');
    expect(html).not.toContain('My answer: yes');
    expect(html).toContain('Your answer:');
    expect(plainText).toContain('Yes, oxygen supports combustion.');
    expect(html).toContain('aria-label="Did you have it?"');
    expect(html).toContain('I had it');
    expect(html).toContain('I missed something');
  });
});
