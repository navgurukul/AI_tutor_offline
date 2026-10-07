import { postJson } from '../http';
import type { Profile, Session } from '../types';

export function createSession(profile: Profile): Promise<Session> {
  return postJson<Session>('/api/v1/sessions', { profile });
}
