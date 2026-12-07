import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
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
    const learnIdx = html.indexOf('LearnActions');
    const hearIdx = html.indexOf('Hear Again');
    const yourTurnIdx = html.indexOf('Your turn');

    expect(metaIdx).toBeGreaterThan(-1);
    expect(learnIdx).toBeGreaterThan(metaIdx);
    expect(hearIdx).toBeGreaterThan(learnIdx);
    expect(yourTurnIdx).toBeGreaterThan(hearIdx);
  });
});
