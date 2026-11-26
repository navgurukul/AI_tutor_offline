import { deleteEmpty, getJson, patchJson, postJson } from '../httpClient';
import type { AboutReplyResult, Profile, ProfileCreate, ProfileList, ProfileUpdate } from '../types';

/** The profiles on this laptop, oldest first, as the backend keeps them. */
export function listProfiles(limit = 100, offset = 0): Promise<ProfileList> {
  return getJson<ProfileList>(`/api/v2/profiles?limit=${limit}&offset=${offset}`);
}

/** Creates and saves a profile. Fails with PROFILE_NAME_TAKEN (409) when the name is in use. */
export function createProfile(body: ProfileCreate): Promise<Profile> {
  return postJson<Profile>('/api/v2/profiles', body);
}

/** Changes only the fields sent, such as what the student told the tutor about themselves. */
export function updateProfile(profileId: string, body: ProfileUpdate): Promise<Profile> {
  return patchJson<Profile>(`/api/v2/profiles/${profileId}`, body);
}

/** The student's reply to a question the first chat asked (what they enjoy, or how they like
 * things explained), read and saved by the backend. `question`: it was a study question. */
export function readAboutReply(
  profileId: string,
  asked: 'interests' | 'style',
  reply: string,
): Promise<AboutReplyResult> {
  return postJson<AboutReplyResult>(`/api/v2/profiles/${profileId}/about`, { asked, reply });
}

/** Deletes the profile with all its chats. */
export function deleteProfile(profileId: string): Promise<void> {
  return deleteEmpty(`/api/v2/profiles/${profileId}`);
}
