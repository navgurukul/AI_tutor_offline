import { useCallback } from 'react';
import { useProfileStore } from '../profiles/profileStore';
import type { UserProfile } from '../profiles/profileTypes';

export type PreferenceCategory =
  | 'interests'
  | 'hobbies'
  | 'favourite_games'
  | 'movie_preferences'
  | 'favouriteGames'
  | 'moviePreferences';

/**
 * Hook to read student personalization preferences & completion status,
 * and save newly captured preferences during progressive profiling in chat.
 */
export function usePreferenceCapture() {
  const { activeProfile, updateActive } = useProfileStore();

  const missingFields = activeProfile?.preferencesStatus?.missing_fields ?? [];
  const isComplete =
    activeProfile?.preferencesStatus?.is_complete ??
    Boolean(
      (activeProfile?.interests?.length ?? 0) > 0 &&
        (activeProfile?.hobbies?.length ?? 0) > 0 &&
        (activeProfile?.favouriteGames?.length ?? 0) > 0 &&
        (activeProfile?.moviePreferences?.length ?? 0) > 0,
    );

  const capturePreference = useCallback(
    async (
      category: PreferenceCategory,
      values: string[],
      mode: 'append' | 'replace' = 'append',
    ): Promise<UserProfile | null> => {
      if (!activeProfile) return null;

      const keyMap: Record<
        PreferenceCategory,
        'interests' | 'hobbies' | 'favourite_games' | 'movie_preferences'
      > = {
        interests: 'interests',
        hobbies: 'hobbies',
        favourite_games: 'favourite_games',
        favouriteGames: 'favourite_games',
        movie_preferences: 'movie_preferences',
        moviePreferences: 'movie_preferences',
      };
      const backendKey = keyMap[category];

      const currentMap: Record<
        'interests' | 'hobbies' | 'favourite_games' | 'movie_preferences',
        string[]
      > = {
        interests: activeProfile.interests ?? [],
        hobbies: activeProfile.hobbies ?? [],
        favourite_games: activeProfile.favouriteGames ?? [],
        movie_preferences: activeProfile.moviePreferences ?? [],
      };

      const current = currentMap[backendKey] ?? [];
      const updatedValues =
        mode === 'append'
          ? Array.from(new Set([...current, ...values]))
          : values;

      return await updateActive({
        [backendKey]: updatedValues,
      });
    },
    [activeProfile, updateActive],
  );

  return {
    profile: activeProfile,
    preferences: {
      interests: activeProfile?.interests ?? [],
      hobbies: activeProfile?.hobbies ?? [],
      favouriteGames: activeProfile?.favouriteGames ?? [],
      moviePreferences: activeProfile?.moviePreferences ?? [],
    },
    preferencesStatus: activeProfile?.preferencesStatus,
    missingFields,
    isComplete,
    capturePreference,
  };
}
