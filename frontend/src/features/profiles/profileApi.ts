import { createProfile as createBackendProfile, listProfiles, updateProfile } from '../../api/endpoints/profiles';
import type { Profile, ProfileUpdate } from '../../api/types';
import type { AboutMeInput, ClassNum, CreateProfileInput, UserProfile } from './profileTypes';

/** The screens' profile, from the backend's (profile_id, class_level, avatar). */
export function toUserProfile(profile: Profile): UserProfile {
  return {
    id: profile.profile_id,
    name: profile.name,
    animalId: profile.avatar ?? '',
    classNum: profile.class_level as ClassNum,
    createdAt: Date.parse(profile.created_at),
    interests: profile.interests ?? [],
    hobbies: profile.hobbies ?? [],
    favouriteGames: profile.favourite_games ?? [],
    moviePreferences: profile.movie_preferences ?? [],
    preferencesStatus: profile.preferences_status,
    explainStyle: profile.explain_style ?? null,
    onboarded: Boolean(profile.onboarded_at),
    notes: profile.notes ?? [],
    privacy: profile.privacy
      ? {
          version: profile.privacy.version,
          choice: profile.privacy.choice,
          answeredAt: Date.parse(profile.privacy.answered_at),
        }
      : null,
  };
}

/** Every profile on this laptop, oldest first so the picker keeps its order. */
export async function fetchProfiles(): Promise<UserProfile[]> {
  const profiles: Profile[] = [];
  for (let offset = 0; ; offset += 100) {
    const page = await listProfiles(100, offset);
    profiles.push(...page.profiles);
    if (!page.has_more) break;
  }
  return profiles.map(toUserProfile);
}

export async function createProfile(input: CreateProfileInput): Promise<UserProfile> {
  const created = await createBackendProfile({
    name: input.name.trim(),
    class: input.classNum,
    avatar: input.animalId,
    ...(input.interests?.length ? { interests: input.interests } : {}),
    ...(input.hobbies?.length ? { hobbies: input.hobbies } : {}),
    ...(input.favouriteGames?.length ? { favourite_games: input.favouriteGames } : {}),
    ...(input.moviePreferences?.length ? { movie_preferences: input.moviePreferences } : {}),
    ...(input.explainStyle ? { explain_style: input.explainStyle } : {}),
  });
  return toUserProfile(created);
}

/** Saves what the student told the tutor about themselves, and that the getting-to-know-you
 * chat is done, so it is not offered again. Skipping it saves nothing else. */
export async function saveAboutMe(profileId: string, about: AboutMeInput | null): Promise<UserProfile> {
  const updated = await updateProfile(
    profileId,
    about
      ? {
          interests: about.interests,
          ...(about.hobbies !== undefined ? { hobbies: about.hobbies } : {}),
          ...(about.favouriteGames !== undefined ? { favourite_games: about.favouriteGames } : {}),
          ...(about.moviePreferences !== undefined ? { movie_preferences: about.moviePreferences } : {}),
          explain_style: about.explainStyle,
          onboarded: true,
          ...(about.notes !== undefined ? { notes: about.notes } : {}),
        }
      : { onboarded: true },
  );
  return toUserProfile(updated);
}

/** Changes only the fields sent: an undo of something learned, or the preferences nudge answered. */
export async function patchProfile(profileId: string, update: ProfileUpdate): Promise<UserProfile> {
  return toUserProfile(await updateProfile(profileId, update));
}
