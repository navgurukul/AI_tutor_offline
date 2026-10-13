import { afterEach, describe, expect, it, vi } from 'vitest';

import { createProfile, fetchProfiles } from './profileApi';

const DOLPHIN = {
  profile_id: 'e4b7c2a19f3d4e6b8a0c5d7f9e1b3a26',
  name: 'Bright Dolphin',
  class_level: 9,
  avatar: 'dolphin',
  created_at: '2026-10-12T00:00:00Z',
  updated_at: '2026-10-12T00:00:00Z',
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('profileApi', () => {
  it("shows the backend's profiles with the screens' keys", async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ profiles: [DOLPHIN], has_more: false })),
    );

    expect(await fetchProfiles()).toEqual([
      {
        id: DOLPHIN.profile_id,
        name: 'Bright Dolphin',
        animalId: 'dolphin',
        classNum: 9,
        createdAt: Date.parse(DOLPHIN.created_at),
      },
    ]);
  });

  it('creates a profile through the backend, with the documented payload', async () => {
    const fetchMock = vi.fn(async () => Response.json({ ...DOLPHIN, name: 'Asha', avatar: 'owl' }, { status: 201 }));
    vi.stubGlobal('fetch', fetchMock);

    const created = await createProfile({ name: ' Asha ', animalId: 'owl', classNum: 9 });

    expect(created).toMatchObject({ name: 'Asha', animalId: 'owl', classNum: 9 });
    const init = (fetchMock.mock.calls[0] as unknown[])[1] as RequestInit;
    expect(JSON.parse(String(init.body))).toEqual({ name: 'Asha', class: 9, avatar: 'owl' });
  });
});
