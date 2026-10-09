import { postJson } from '../http';
import { paths } from '../paths';
import type { Profile, Session } from '../types';

export function createSession(profile: Profile): Promise<Session> {
  return postJson<Session>(paths.sessions, { profile });
}
