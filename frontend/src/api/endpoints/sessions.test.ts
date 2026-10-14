import { afterEach, describe, expect, it, vi } from 'vitest';

import { getSession, getTurn, listProfileSessions, listTurns } from './sessions';

const PROFILE = 'e4b7c2a19f3d4e6b8a0c5d7f9e1b3a26';
const SESSION = '5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e';

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('session and history calls (API v1)', () => {
  it('reach the paths the backend serves', async () => {
    const fetchMock = vi.fn(async () => new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } }));
    vi.stubGlobal('fetch', fetchMock);

    await listProfileSessions(PROFILE, 100, 0);
    await getSession(PROFILE, SESSION);
    await listTurns(PROFILE, SESSION);
    await getTurn(PROFILE, SESSION, 'a'.repeat(32));

    expect(fetchMock.mock.calls.map((call) => (call as unknown[])[0])).toEqual([
      `/api/v2/profiles/${PROFILE}/sessions?limit=100&offset=0`,
      `/api/v2/profiles/${PROFILE}/sessions/${SESSION}`,
      `/api/v2/profiles/${PROFILE}/sessions/${SESSION}/turns?limit=100&offset=0`,
      `/api/v2/profiles/${PROFILE}/sessions/${SESSION}/turns/${'a'.repeat(32)}`,
    ]);
  });
});
