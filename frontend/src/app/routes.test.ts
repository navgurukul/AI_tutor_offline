import { describe, expect, it } from 'vitest';

import { hashes, parseRoute } from './routes';

const PROFILE_ID = 'e4b7c2a19f3d4e6b8a0c5d7f9e1b3a26';
const CHAT_ID = '5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e';

describe('parseRoute', () => {
  it('starts at the start, wherever that is', () => {
    for (const hash of ['', '#', '#/']) expect(parseRoute(hash), hash).toEqual({ name: 'start' });
  });

  it('reads the welcome, profile list and new profile screens', () => {
    expect(parseRoute(hashes.welcome)).toEqual({ name: 'welcome' });
    expect(parseRoute(hashes.profiles)).toEqual({ name: 'profiles' });
    expect(parseRoute(hashes.newProfile)).toEqual({ name: 'new-profile' });
  });

  it("reads a profile's new chat and one of its chats", () => {
    expect(parseRoute(hashes.chat(PROFILE_ID))).toEqual({
      name: 'chat',
      profileId: PROFILE_ID,
      chatId: null,
    });
    expect(parseRoute(hashes.chat(PROFILE_ID, CHAT_ID))).toEqual({
      name: 'chat',
      profileId: PROFILE_ID,
      chatId: CHAT_ID,
    });
  });

  it('knows nothing of other pages or malformed ids', () => {
    for (const hash of ['#/library', '#/chat', '#/profiles/x/chat', `#/profiles/${PROFILE_ID}`]) {
      expect(parseRoute(hash), hash).toEqual({ name: 'unknown' });
    }
  });
});
