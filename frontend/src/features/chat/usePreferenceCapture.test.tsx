import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { usePreferenceCapture } from './usePreferenceCapture';
import * as profileStoreModule from '../profiles/profileStore';
import type { UserProfile } from '../profiles/profileTypes';

describe('usePreferenceCapture', () => {
  const mockProfile: UserProfile = {
    id: 'p1',
    name: 'Asha',
    animalId: 'owl',
    classNum: 9,
    createdAt: 1000,
    interests: ['space'],
    hobbies: [],
    favouriteGames: ['cricket'],
    moviePreferences: [],
    preferencesStatus: {
      is_complete: false,
      missing_fields: ['hobbies', 'movie_preferences'],
    },
    explainStyle: 'short',
    onboarded: true,
    notes: [],
    privacy: null,
  };

  it('reads preferences, completion status, and missing fields from activeProfile', () => {
    let capturedResult: any = null;
    vi.spyOn(profileStoreModule, 'useProfileStore').mockReturnValue({
      activeProfile: mockProfile,
      updateActive: vi.fn(),
    } as any);

    function TestComponent() {
      capturedResult = usePreferenceCapture();
      return <div>Test</div>;
    }

    renderToStaticMarkup(<TestComponent />);

    expect(capturedResult.missingFields).toEqual(['hobbies', 'movie_preferences']);
    expect(capturedResult.isComplete).toBe(false);
    expect(capturedResult.preferences).toEqual({
      interests: ['space'],
      hobbies: [],
      favouriteGames: ['cricket'],
      moviePreferences: [],
    });
  });

  it('captures and appends a missing preference using updateActive', async () => {
    let capturedResult: any = null;
    const updateActiveMock = vi.fn().mockResolvedValue({
      ...mockProfile,
      hobbies: ['drawing'],
      preferencesStatus: {
        is_complete: false,
        missing_fields: ['movie_preferences'],
      },
    });

    vi.spyOn(profileStoreModule, 'useProfileStore').mockReturnValue({
      activeProfile: mockProfile,
      updateActive: updateActiveMock,
    } as any);

    function TestComponent() {
      capturedResult = usePreferenceCapture();
      return <div>Test</div>;
    }

    renderToStaticMarkup(<TestComponent />);

    await capturedResult.capturePreference('hobbies', ['drawing']);

    expect(updateActiveMock).toHaveBeenCalledWith({
      hobbies: ['drawing'],
    });
  });

  it('correctly maps camelCase keys to backend snake_case keys', async () => {
    let capturedResult: any = null;
    const updateActiveMock = vi.fn().mockResolvedValue(mockProfile);

    vi.spyOn(profileStoreModule, 'useProfileStore').mockReturnValue({
      activeProfile: mockProfile,
      updateActive: updateActiveMock,
    } as any);

    function TestComponent() {
      capturedResult = usePreferenceCapture();
      return <div>Test</div>;
    }

    renderToStaticMarkup(<TestComponent />);

    await capturedResult.capturePreference('favouriteGames', ['badminton']);

    // Should append 'badminton' to existing ['cricket']
    expect(updateActiveMock).toHaveBeenCalledWith({
      favourite_games: ['cricket', 'badminton'],
    });
  });
});
