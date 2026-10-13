import { getJson, postJson } from '../httpClient';
import type { ProfileCreate, StudentProfile, StudentProfileList } from '../types';

/** The profiles on this laptop, oldest first, as the backend keeps them. */
export function listProfiles(limit = 100, offset = 0): Promise<StudentProfileList> {
  return getJson<StudentProfileList>(`/api/v1/profiles?limit=${limit}&offset=${offset}`);
}

/** Creates a profile. Until the backend builds it, this fails with NOT_IMPLEMENTED (501). */
export function createProfile(body: ProfileCreate): Promise<StudentProfile> {
  return postJson<StudentProfile>('/api/v1/profiles', body);
}
