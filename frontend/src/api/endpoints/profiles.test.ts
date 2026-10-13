import { afterEach, describe, expect, it, vi } from 'vitest';

import { createProfile, listProfiles } from './profiles';

const ASHA = {
  profile_id: '01a13462ae707479acf738b9288d7b6d',
  name: 'Asha',
  class_level: 9,
  avatar: 'owl',
  created_at: '2026-10-13T08:30:44.848432Z',
  updated_at: '2026-10-13T08:30:44.848432Z',
};

function respond(status: number, body: unknown) {
  const fetchMock = vi.fn(
    async () => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }),
  );
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('profile calls', () => {
  it('list the profiles the backend keeps', async () => {
    const fetchMock = respond(200, { profiles: [ASHA], has_more: false });
    await expect(listProfiles()).resolves.toEqual({ profiles: [ASHA], has_more: false });
    expect(fetchMock).toHaveBeenCalledWith('/api/v2/profiles?limit=100&offset=0', expect.anything());
  });

  it('send the create payload and return the saved profile', async () => {
    const fetchMock = respond(201, ASHA);

    await expect(createProfile({ name: 'Asha', class: 9, avatar: 'owl' })).resolves.toEqual(ASHA);
    expect(fetchMock).toHaveBeenCalledWith('/api/v2/profiles', expect.anything());
    const init = (fetchMock.mock.calls[0] as unknown[])[1] as RequestInit;
    expect(init.method).toBe('POST');
    expect(JSON.parse(String(init.body))).toEqual({ name: 'Asha', class: 9, avatar: 'owl' });
  });

  it('pass on a taken name', async () => {
    respond(409, {
      type: 'urn:ai-tutor:error:profile-name-taken',
      title: 'Name already taken',
      status: 409,
      code: 'PROFILE_NAME_TAKEN',
      detail: 'Another profile is already called Asha.',
      hint: 'Choose a different name.',
    });
    await expect(createProfile({ name: 'Asha', class: 9 })).rejects.toMatchObject({
      problem: { code: 'PROFILE_NAME_TAKEN', status: 409 },
    });
  });
});
