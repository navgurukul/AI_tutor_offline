import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as sessionsApi from '../../../api/endpoints/sessions';
import * as practiceCardModule from '../../practice/PracticeCard';
import PrivacyGate from '../../privacy/PrivacyGate';
import { OPEN_ABOUT_ME } from '../../privacy/switchChoice';
import * as profileStoreModule from '../../profiles/profileStore';
import type { UserProfile } from '../../profiles/profileTypes';
import * as chatStoreModule from '../chatStore';
import * as messageListModule from '../components/MessageList';
import * as tutorAnswerModule from '../components/TutorAnswer';
import ChatPage from './ChatPage';

const navigatedTo: Array<{ to: string; replace?: boolean }> = [];

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom');
  return {
    ...actual,
    Navigate: (props: { to: string; replace?: boolean }) => {
      navigatedTo.push({ to: props.to, replace: props.replace });
      return <div data-redirect={props.to} />;
    },
  };
});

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
  navigatedTo.length = 0;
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

  it('passes target turnId into ask when clicking Make It Simpler on an earlier turn', () => {
    const askMock = vi.fn(async () => {});
    const capturedAnswers: Array<{ text: string; onExplainSimpler?: () => void }> = [];
    const RealTutorAnswer = tutorAnswerModule.default;
    vi.spyOn(tutorAnswerModule, 'default').mockImplementation((props) => {
      capturedAnswers.push({ text: props.text, onExplainSimpler: props.onExplainSimpler });
      return <RealTutorAnswer {...props} />;
    });

    const multiTurnChat = {
      id: 'session-simpler',
      profileId: 'profile-1',
      title: 'Physics',
      titled: true,
      messages: [
        { id: 'm1', role: 'student' as const, text: 'What is inertia?', at: 1000 },
        {
          id: 'm2',
          turnId: 'turn-1',
          role: 'tutor' as const,
          text: 'Inertia resists changes in motion.',
          at: 1001,
        },
        { id: 'm3', role: 'student' as const, text: 'What is friction?', at: 1002 },
        {
          id: 'm4',
          turnId: 'turn-2',
          role: 'tutor' as const,
          text: 'Friction opposes motion between surfaces.',
          at: 1003,
        },
        { id: 'm5', role: 'student' as const, text: 'What is momentum?', at: 1004 },
        {
          id: 'm6',
          turnId: 'turn-3',
          role: 'tutor' as const,
          text: 'Momentum is mass times velocity.',
          at: 1005,
        },
      ],
      createdAt: 1000,
      updatedAt: 1005,
    };

    mockChatStore({
      chats: [multiTurnChat],
      activeChatId: 'session-simpler',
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

    const turn1Answer = capturedAnswers.find((a) => a.text.includes('Inertia resists'));
    expect(turn1Answer?.onExplainSimpler).toBeDefined();
    turn1Answer!.onExplainSimpler!();

    expect(askMock).toHaveBeenCalledWith('Can you explain this simpler?', 'text', {
      keepPages: true,
      simplifyTurnId: 'turn-1',
    });
  });

  it('passes answered turnId to ask on fallback, renders inline explanation, and saves self-check', async () => {
    const askMock = vi.fn(async () => {});
    const answerMock = vi.spyOn(sessionsApi, 'answerPractice').mockResolvedValue({ right: false, answer: null, attempt_id: 'att-1' });
    const selfCheckMock = vi.spyOn(sessionsApi, 'selfCheckPractice').mockResolvedValue();
    const cards: Array<{ question: string; onAnswer: (r: string) => Promise<unknown>; onExplain: (r: string, id: string | null) => void; onSelfCheck: (id: string, ok: boolean) => void }> = [];
    const RealCard = practiceCardModule.default;
    vi.spyOn(practiceCardModule, 'default').mockImplementation((p) => { cards.push(p); return <RealCard {...p} />; });

    const chat = {
      id: 'session-multi', profileId: 'profile-1', title: 'Combustion', titled: true, createdAt: 1000, updatedAt: 1005,
      messages: [
        { id: 'm1', role: 'student' as const, text: 'What is combustion?', at: 1000 },
        { id: 'm2', turnId: 'turn-1', role: 'tutor' as const, text: 'Burning.\n\nPractice question: Needs oxygen?', practiceAttempt: { attemptId: 'att-1', selfCheck: null }, at: 1001 },
        { id: 'm3', role: 'student' as const, text: 'Fast?', at: 1002 },
        { id: 'm4', turnId: 'turn-2', role: 'tutor' as const, text: 'Candle.\n\nPractice question: Candle fast?', at: 1003 },
        { id: 'm5', role: 'student' as const, text: 'My answer: yes', practiceTurnId: 'turn-1', at: 1004 },
        { id: 'm6', turnId: 'turn-3', role: 'tutor' as const, text: 'Yes, oxygen supports combustion.', practiceTurnId: 'turn-1', at: 1005 },
      ],
    };
    mockChatStore({ chats: [chat], activeChatId: 'session-multi', activeChat: chat, ask: askMock });
    mockProfileStore({ activeProfile: mockProfile, profiles: [mockProfile], hasProfiles: true });
    const html = renderToStaticMarkup(<MemoryRouter initialEntries={['/chat']}><ChatPage /></MemoryRouter>);
    const turn1 = cards.find((c) => c.question === 'Needs oxygen?')!;
    await turn1.onAnswer('yes');
    expect(answerMock).toHaveBeenCalledWith('profile-1', 'session-multi', 'turn-1', 'Needs oxygen?', 'yes');
    turn1.onExplain('yes', 'att-1');
    expect(askMock).toHaveBeenCalledWith('My answer: yes', 'text', { keepPages: true, practiceAnswer: true, practiceTurnId: 'turn-1' });
    turn1.onSelfCheck('att-1', true);
    expect(selfCheckMock).toHaveBeenCalledWith('profile-1', 'att-1', true);
    expect(html).not.toContain('My answer: yes');
    expect(html).toContain('Answered');
    const cardHtml = (explanation: practiceCardModule.PracticeExplanation) => renderToStaticMarkup(
      <RealCard question="Needs oxygen?" explanation={explanation} onAnswer={async () => ({ right: false, answer: null, attempt_id: null })} onExplain={vi.fn()} onSelfCheck={vi.fn()} onHint={async () => ({ hint: null, source: null })} />,
    );
    const completed = cardHtml({ reply: 'yes', text: 'Yes, oxygen supports combustion.', streaming: false, attemptId: 'att-1', selfCheck: null });
    expect(completed.replace(/<[^>]+>/g, '').replace(/\s+/g, ' ')).toContain('Yes, oxygen supports combustion.');
    expect(completed).toContain('aria-label="Did you have it?"');
    expect(cardHtml({ reply: 'yes', text: '', streaming: true })).toContain('Your answer is saved. Writing the right answer here...');
  });

  it('preserves practice options when retrying a failed practice explanation and keeps normal retries plain', () => {
    const askMock = vi.fn(async () => {});
    const retries: Array<(() => void) | undefined> = [];
    const RealList = messageListModule.default;
    vi.spyOn(messageListModule, 'default').mockImplementation((p) => { retries.push(p.onRetry); return <RealList {...p} />; });
    mockProfileStore({ activeProfile: mockProfile, profiles: [mockProfile], hasProfiles: true });
    const base = { id: 's1', profileId: 'profile-1', title: 'T', titled: true, createdAt: 1, updatedAt: 2 };
    const practiceFail = { ...base, messages: [{ id: 'm1', turnId: 'turn-1', role: 'tutor' as const, text: 'Q\n\nPractice question: Why?', at: 1 }, { id: 'm2', role: 'student' as const, text: 'My answer: yes', practiceTurnId: 'turn-1', at: 2 }] };
    mockChatStore({ chats: [practiceFail], activeChatId: 's1', activeChat: practiceFail, retryAllowed: true, ask: askMock });
    renderToStaticMarkup(<MemoryRouter initialEntries={['/chat']}><ChatPage /></MemoryRouter>);
    retries.at(-1)?.();
    expect(askMock).toHaveBeenCalledWith('My answer: yes', 'text', { keepPages: true, practiceAnswer: true, practiceTurnId: 'turn-1' });
    const normalFail = { ...base, messages: [{ id: 'm3', role: 'student' as const, text: 'What is force?', at: 3 }] };
    mockChatStore({ chats: [normalFail], activeChatId: 's1', activeChat: normalFail, retryAllowed: true, ask: askMock });
    renderToStaticMarkup(<MemoryRouter initialEntries={['/chat']}><ChatPage /></MemoryRouter>);
    retries.at(-1)?.();
    expect(askMock).toHaveBeenLastCalledWith('What is force?');
  });
});

describe('ChatPage after switching to "I\'m in" (#34)', () => {
  const render = (state: unknown) => {
    mockChatStore();
    mockProfileStore({ activeProfile: mockProfile, profiles: [mockProfile], hasProfiles: true });
    return renderToStaticMarkup(
      <MemoryRouter initialEntries={[{ pathname: '/chat', state }]}>
        <ChatPage />
      </MemoryRouter>,
    );
  };

  it('opens My Preferences when the Privacy page sends the student here to be asked', () => {
    expect(render(OPEN_ABOUT_ME)).toContain('id="my-preferences"');
  });

  it('opens the chat as usual otherwise', () => {
    expect(render(null)).not.toContain('id="my-preferences"');
  });
});

describe('ChatPage profile hydration guard', () => {
  it('waits in a loading state instead of redirecting while profiles are hydrating', () => {
    mockChatStore();
    mockProfileStore({ isLoading: true, activeProfile: null });

    const html = renderToStaticMarkup(
      <MemoryRouter initialEntries={['/chat']}>
        <Routes>
          <Route path="/chat" element={<ChatPage />} />
          <Route path="/profiles" element={<div>Profile Picker</div>} />
        </Routes>
      </MemoryRouter>,
    );

    expect(html).toContain('aria-busy="true"');
    expect(navigatedTo).toEqual([]);
  });

  it('redirects to /profiles after hydration finishes with no active profile', () => {
    mockChatStore();
    mockProfileStore({ isLoading: false, activeProfile: null });

    const html = renderToStaticMarkup(
      <MemoryRouter initialEntries={['/chat']}>
        <Routes>
          <Route path="/chat" element={<ChatPage />} />
          <Route path="/profiles" element={<div>Profile Picker</div>} />
        </Routes>
      </MemoryRouter>,
    );

    expect(html).toContain('data-redirect="/profiles"');
    expect(navigatedTo).toEqual([{ to: '/profiles', replace: true }]);
  });

  it('stays on /chat and renders the restored student profile after hydration', () => {
    mockChatStore();
    mockProfileStore({
      isLoading: false,
      activeProfile: mockProfile,
      profiles: [mockProfile],
      hasProfiles: true,
    });

    const html = renderToStaticMarkup(
      <MemoryRouter initialEntries={['/chat']}>
        <Routes>
          <Route
            path="/chat"
            element={
              <PrivacyGate>
                <ChatPage />
              </PrivacyGate>
            }
          />
          <Route path="/profiles" element={<div>Profile Picker</div>} />
        </Routes>
      </MemoryRouter>,
    );

    expect(html).toContain('Asha');
    expect(html).toContain('Class 9');
    expect(html).not.toContain('Profile Picker');
  });

  it('keeps PrivacyGate in a loading state while profiles are hydrating', () => {
    mockProfileStore({ isLoading: true, activeProfile: null });

    const html = renderToStaticMarkup(
      <MemoryRouter initialEntries={['/chat']}>
        <PrivacyGate>
          <div>Chat Content</div>
        </PrivacyGate>
      </MemoryRouter>,
    );

    expect(html).toContain('aria-busy="true"');
    expect(html).not.toContain('Chat Content');
  });

  it('persists and clears active chat session ID scoped by profileId', () => {
    const store = new Map<string, string>();
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => store.set(key, value),
      removeItem: (key: string) => store.delete(key),
    });

    chatStoreModule.writeStoredChatId('profile-1', 'session-abc');
    chatStoreModule.writeStoredChatId('profile-2', 'session-xyz');

    expect(chatStoreModule.readStoredChatId('profile-1')).toBe('session-abc');
    expect(chatStoreModule.readStoredChatId('profile-2')).toBe('session-xyz');
    expect(store.has('ai_tutor_active_chat_profile-1')).toBe(true);

    chatStoreModule.writeStoredChatId('profile-1', null);
    expect(chatStoreModule.readStoredChatId('profile-1')).toBeNull();
    expect(chatStoreModule.readStoredChatId('profile-2')).toBe('session-xyz');
  });

  it('waits while restoring the active chat instead of flashing the New Chat landing prompt', () => {
    mockChatStore({ isRestoringChat: true });
    mockProfileStore({
      isLoading: false,
      activeProfile: mockProfile,
      profiles: [mockProfile],
      hasProfiles: true,
    });

    const html = renderToStaticMarkup(
      <MemoryRouter initialEntries={['/chat']}>
        <ChatPage />
      </MemoryRouter>,
    );

    expect(html).toContain('aria-label="Loading chat"');
    expect(html).not.toContain('What do you want to understand today?');
  });

  it('renders the restored chat conversation and highlights it in the sidebar', () => {
    const restoredChat = {
      id: 'session-1',
      profileId: 'profile-1',
      title: 'What is inertia?',
      titled: true,
      messages: [
        { id: 'm1', role: 'student' as const, text: 'What is inertia?', at: 1000 },
        { id: 'm2', role: 'tutor' as const, text: 'Inertia is resistance to motion change.', at: 1001 },
      ],
      createdAt: 1000,
      updatedAt: 1001,
    };

    mockChatStore({
      chats: [restoredChat],
      activeChatId: 'session-1',
      activeChat: restoredChat,
      isRestoringChat: false,
    });
    mockProfileStore({
      isLoading: false,
      activeProfile: mockProfile,
      profiles: [mockProfile],
      hasProfiles: true,
    });

    const html = renderToStaticMarkup(
      <MemoryRouter initialEntries={['/chat']}>
        <ChatPage />
      </MemoryRouter>,
    );

    expect(html).toContain('aria-current="page"');
    expect(html).toContain('What is inertia?');
    expect(html).toContain('resistance');
    expect(html).not.toContain('What do you want to understand today?');
  });
});
