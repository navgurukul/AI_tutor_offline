import { afterEach, describe, expect, it, vi } from 'vitest';

import { createProfile, listProfiles } from './profiles';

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
    const fetchMock = respond(200, { profiles: [], has_more: false });
    await expect(listProfiles()).resolves.toEqual({ profiles: [], has_more: false });
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/profiles?limit=100&offset=0', expect.anything());
  });

  it("send the create payload and pass on the backend's answer, such as NOT_IMPLEMENTED", async () => {
    const fetchMock = respond(501, {
      type: 'urn:ai-tutor:error:not-implemented',
      title: 'Not implemented yet',
      status: 501,
      code: 'NOT_IMPLEMENTED',
      detail: "Creating a profile isn't implemented in the backend yet.",
      hint: 'This needs to be implemented in the backend.',
    });

    await expect(createProfile({ name: 'Asha', class: 9, avatar: 'owl' })).rejects.toMatchObject({
      problem: { code: 'NOT_IMPLEMENTED', status: 501 },
    });
    const init = (fetchMock.mock.calls[0] as unknown[])[1] as RequestInit;
    expect(JSON.parse(String(init.body))).toEqual({ name: 'Asha', class: 9, avatar: 'owl' });
  });
});
