import { afterEach, describe, expect, it, vi } from 'vitest';

import { createSession, getSession, getTurn, listProfileSessions, listTurns } from './sessions';

const PROFILE = 'e4b7c2a19f3d4e6b8a0c5d7f9e1b3a26';
const SESSION = '5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e';

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('session and history calls (API v1)', () => {
  it('reach the paths the backend serves', async () => {
    const fetchMock = vi.fn(async () => new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } }));
    vi.stubGlobal('fetch', fetchMock);

    await listProfileSessions(PROFILE, 100);
    await getSession(SESSION);
    await listTurns(SESSION);
    await getTurn(SESSION, 'a'.repeat(32));

    expect(fetchMock.mock.calls.map((call) => (call as unknown[])[0])).toEqual([
      `/api/v1/profiles/${PROFILE}/sessions?limit=100`,
      `/api/v1/sessions/${SESSION}`,
      `/api/v1/sessions/${SESSION}/turns?limit=100`,
      `/api/v1/sessions/${SESSION}/turns/${'a'.repeat(32)}`,
    ]);
  });

  it("starts a chat under the student it belongs to", async () => {
    const fetchMock = vi.fn(async () => new Response('{"session_id":"x"}', { status: 201, headers: { 'Content-Type': 'application/json' } }));
    vi.stubGlobal('fetch', fetchMock);

    await createSession({ grade: 9, subject: 'science' }, PROFILE);
    const init = (fetchMock.mock.calls[0] as unknown[])[1] as RequestInit;
    expect(JSON.parse(String(init.body))).toEqual({ profile: { grade: 9, subject: 'science' }, profile_id: PROFILE });
  });
});
