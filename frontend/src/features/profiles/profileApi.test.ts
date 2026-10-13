import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createProfile, deleteProfile, fetchProfiles, loadStoredProfiles } from './profileApi';

let storage: Record<string, string> = {};

beforeEach(() => {
  storage = {};
  vi.stubGlobal('localStorage', {
    getItem: vi.fn((key: string) => storage[key] ?? null),
    setItem: vi.fn((key: string, value: string) => {
      storage[key] = value;
    }),
    removeItem: vi.fn((key: string) => {
      delete storage[key];
    }),
    clear: vi.fn(() => {
      storage = {};
    }),
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('profileApi', () => {
  it('creates and persists a profile to localStorage and synchronizes with backend sessions', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ session_id: '123' }), {
        status: 201,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const profile = await createProfile({
      name: 'Curious Butterfly',
      animalId: 'butterfly',
      classNum: 9,
    });

    expect(profile.name).toBe('Curious Butterfly');
    expect(profile.animalId).toBe('butterfly');
    expect(profile.classNum).toBe(9);
    expect(profile.id).toBeDefined();

    // Verify localStorage persistence
    const stored = loadStoredProfiles();
    expect(stored.length).toBe(1);
    expect(stored[0]?.name).toBe('Curious Butterfly');

    // Verify backend /api/v1/sessions call
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/sessions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({
        profile: {
          grade: 9,
          subject: 'science',
          display_name: 'Curious Butterfly',
        },
      }),
    });
  });

  it('clamps classNum to backend supported grades (8..12) when sending to sessions', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ session_id: '123' }), {
        status: 201,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    await createProfile({
      name: 'Young Learner',
      animalId: 'fox',
      classNum: 6,
    });

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/sessions',
      expect.objectContaining({
        body: JSON.stringify({
          profile: {
            grade: 8,
            subject: 'science',
            display_name: 'Young Learner',
          },
        }),
      }),
    );
  });

  it('persists profile even when backend is temporarily unreachable', async () => {
    const fetchMock = vi.fn().mockRejectedValue(new Error('Network offline'));
    vi.stubGlobal('fetch', fetchMock);

    const profile = await createProfile({
      name: 'Offline Learner',
      animalId: 'owl',
      classNum: 10,
    });

    expect(profile.name).toBe('Offline Learner');
    const stored = await fetchProfiles();
    expect(stored.length).toBe(1);
  });

  it('deletes an existing profile from storage', async () => {
    const p1 = await createProfile({ name: 'Asha', animalId: 'lion', classNum: 9 });
    const p2 = await createProfile({ name: 'Ravi', animalId: 'bear', classNum: 10 });
    expect((await fetchProfiles()).length).toBe(2);

    await deleteProfile(p1.id);
    const remaining = await fetchProfiles();
    expect(remaining.length).toBe(1);
    expect(remaining[0]?.id).toBe(p2.id);
  });
});
