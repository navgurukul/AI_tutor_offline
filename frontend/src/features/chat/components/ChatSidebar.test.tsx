import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { ChatSidebar } from './ChatSidebar';
import { ChatHistoryList } from './ChatHistoryList';
import { animals, type Animal } from '../../../shared/utils/animals';

// Mock react-router-dom useNavigate
vi.mock('react-router-dom', () => ({
  useNavigate: () => vi.fn(),
}));

// Mock profile store
vi.mock('../../profiles/profileStore', () => ({
  useProfileStore: () => ({
    setActiveProfile: vi.fn(),
  }),
}));

const mockProfile = {
  name: 'Asha',
  animal: animals[0] as Animal,
  classNum: 9,
};

const mockChats = [
  { id: 'chat-1', title: 'What is inertia?' },
  { id: 'chat-2', title: 'Photosynthesis basics' },
];

describe('ChatHistoryList', () => {
  it('highlights the active chat when isPreferencesOpen is false', () => {
    const html = renderToStaticMarkup(
      <ChatHistoryList
        chats={mockChats}
        activeChatId="chat-1"
        isPreferencesOpen={false}
      />,
    );
    // chat-1 should have aria-current="page"
    expect(html).toContain('aria-current="page"');
    expect(html).toContain('What is inertia?');
  });

  it('removes highlight from all chats when isPreferencesOpen is true', () => {
    const html = renderToStaticMarkup(
      <ChatHistoryList
        chats={mockChats}
        activeChatId="chat-1"
        isPreferencesOpen={true}
      />,
    );
    // No chat should have aria-current="page"
    expect(html).not.toContain('aria-current="page"');
    expect(html).toContain('What is inertia?');
    expect(html).toContain('Photosynthesis basics');
  });
});

describe('ChatSidebar', () => {
  it('highlights the active chat and does not highlight My Preferences when preferences view is closed', () => {
    const html = renderToStaticMarkup(
      <ChatSidebar
        profile={mockProfile}
        chats={mockChats}
        activeChatId="chat-1"
        isPreferencesOpen={false}
        onAboutMe={() => {}}
      />,
    );
    expect(html).toContain('aria-current="page"');
    expect(html).toContain('What is inertia?');
    expect(html).toContain('My Preferences');
    expect(html).not.toContain('footerLinkActive');
  });

  it('removes highlight from active chat and highlights My Preferences pill when isPreferencesOpen is true', () => {
    const html = renderToStaticMarkup(
      <ChatSidebar
        profile={mockProfile}
        chats={mockChats}
        activeChatId="chat-1"
        isPreferencesOpen={true}
        onAboutMe={() => {}}
      />,
    );
    // Active chat highlight removed
    expect(html).not.toContain('aria-current="page"');
    // My Preferences has active class
    expect(html).toContain('My Preferences');
    expect(html).toContain('footerLinkActive');
  });
});
