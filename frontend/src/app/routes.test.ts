import { describe, expect, it } from 'vitest';

import { chatHash, NEW_CHAT_HASH, parseRoute } from './routes';

const CHAT_ID = '5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e';

describe('parseRoute', () => {
  it('reads a new chat', () => {
    expect(parseRoute(NEW_CHAT_HASH)).toEqual({ name: 'new-chat' });
  });

  it('reads a chat by its id', () => {
    expect(parseRoute(chatHash(CHAT_ID))).toEqual({ name: 'chat', chatId: CHAT_ID });
  });

  it('knows nothing of an empty address, another page or a malformed id', () => {
    for (const hash of ['', '#/', '#/library', '#/chat/', '#/chat/not-an-id', `${chatHash(CHAT_ID)}/x`]) {
      expect(parseRoute(hash), hash).toEqual({ name: 'unknown' });
    }
  });
});
