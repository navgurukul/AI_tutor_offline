import { afterEach, describe, expect, it, vi } from 'vitest';

import { createProfile, fetchProfiles, saveAboutMe } from './profileApi';

const DOLPHIN = {
  profile_id: 'e4b7c2a19f3d4e6b8a0c5d7f9e1b3a26',
  name: 'Bright Dolphin',
  class_level: 9,
  avatar: 'dolphin',
  interests: ['cricket'],
  explain_style: 'steps',
  onboarded_at: null,
  notes: ['finds fractions hard'],
  created_at: '2026-10-12T00:00:00Z',
  updated_at: '2026-10-12T00:00:00Z',
  privacy: null,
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
        interests: ['cricket'],
        hobbies: [],
        favouriteGames: [],
        moviePreferences: [],
        preferencesStatus: undefined,
        explainStyle: 'steps',
        onboarded: false,
        notes: ['finds fractions hard'],
        privacy: null,
      },
    ]);
  });

  it('keeps the privacy answer the backend has for a profile', async () => {
    const answered = {
      ...DOLPHIN,
      privacy: { version: '2026-11-25-draft', choice: 'skipped', answered_at: '2026-11-25T10:00:00Z' },
    };
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({ profiles: [answered], has_more: false })));

    const [profile] = await fetchProfiles();

    expect(profile?.privacy).toEqual({
      version: '2026-11-25-draft',
      choice: 'skipped',
      answeredAt: Date.parse('2026-11-25T10:00:00Z'),
    });
  });

  it('creates a profile through the backend, with the documented payload', async () => {
    const fetchMock = vi.fn(async () => Response.json({ ...DOLPHIN, name: 'Asha', avatar: 'owl' }, { status: 201 }));
    vi.stubGlobal('fetch', fetchMock);

    const created = await createProfile({ name: ' Asha ', animalId: 'owl', classNum: 9 });

    expect(created).toMatchObject({ name: 'Asha', animalId: 'owl', classNum: 9 });
    const init = (fetchMock.mock.calls[0] as unknown[])[1] as RequestInit;
    expect(JSON.parse(String(init.body))).toEqual({ name: 'Asha', class: 9, avatar: 'owl' });
  });

  it('sends the hobbies and style chosen as the profile is made, and leaves out what was skipped', async () => {
    const fetchMock = vi.fn(async () => Response.json(DOLPHIN, { status: 201 }));
    vi.stubGlobal('fetch', fetchMock);

    await createProfile({
      name: 'Asha', animalId: 'owl', classNum: 9, interests: ['football'], explainStyle: 'short',
    });
    await createProfile({ name: 'Ravi', animalId: 'owl', classNum: 9, interests: [], explainStyle: null });

    const bodies = fetchMock.mock.calls.map((call) => JSON.parse(String(((call as unknown[])[1] as RequestInit).body)));
    expect(bodies).toEqual([
      { name: 'Asha', class: 9, avatar: 'owl', interests: ['football'], explain_style: 'short' },
      { name: 'Ravi', class: 9, avatar: 'owl' },
    ]);
  });

  it('saves what the student told the tutor and that it is done, or only that it was skipped', async () => {
    const fetchMock = vi.fn(async () =>
      Response.json({ ...DOLPHIN, onboarded_at: '2026-11-19T10:00:00Z' }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const saved = await saveAboutMe(DOLPHIN.profile_id, { interests: ['cricket'], explainStyle: 'short' });
    await saveAboutMe(DOLPHIN.profile_id, null);
    await saveAboutMe(DOLPHIN.profile_id, { interests: [], explainStyle: null, notes: [] });

    expect(saved.onboarded).toBe(true);
    const bodies = fetchMock.mock.calls.map((call) => JSON.parse(String(((call as unknown[])[1] as RequestInit).body)));
    expect(bodies).toEqual([
      { interests: ['cricket'], explain_style: 'short', onboarded: true },
      { onboarded: true },
      { interests: [], explain_style: null, onboarded: true, notes: [] },
    ]);
    expect(((fetchMock.mock.calls[0] as unknown[])[1] as RequestInit).method).toBe('PATCH');
  });
});
