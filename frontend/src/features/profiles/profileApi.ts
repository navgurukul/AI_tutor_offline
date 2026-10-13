import { createProfile as createBackendProfile, listProfiles } from '../../api/endpoints/profiles';
import type { StudentProfile } from '../../api/types';
import type { ClassNum, CreateProfileInput, UserProfile } from './profileTypes';

/** The screens' profile, from the backend's (profile_id, class_level, avatar). */
export function toUserProfile(profile: StudentProfile): UserProfile {
  return {
    id: profile.profile_id,
    name: profile.name,
    animalId: profile.avatar ?? '',
    classNum: profile.class_level as ClassNum,
    createdAt: Date.parse(profile.created_at),
  };
}

/** Every profile on this laptop, oldest first so the picker keeps its order. */
export async function fetchProfiles(): Promise<UserProfile[]> {
  const profiles: StudentProfile[] = [];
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
  });
  return toUserProfile(created);
}
