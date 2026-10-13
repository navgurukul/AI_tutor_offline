import { getJson, postJson } from '../httpClient';
import type { Profile, Session, SessionList, Turn, TurnList } from '../types';

/** Starts a chat. With `profileId` it lists under that student's history. */
export function createSession(profile: Profile, profileId?: string): Promise<Session> {
  return postJson<Session>('/api/v1/sessions', profileId ? { profile, profile_id: profileId } : { profile });
}

/** A student's chats, most recently active first: the saved ones and those of this run. */
export function listProfileSessions(profileId: string, limit = 50): Promise<SessionList> {
  return getJson<SessionList>(`/api/v1/profiles/${profileId}/sessions?limit=${limit}`);
}

export function getSession(sessionId: string): Promise<Session> {
  return getJson<Session>(`/api/v1/sessions/${sessionId}`);
}

/** A chat's questions and answers, oldest first. */
export function listTurns(sessionId: string, limit = 100): Promise<TurnList> {
  return getJson<TurnList>(`/api/v1/sessions/${sessionId}/turns?limit=${limit}`);
}

export function getTurn(sessionId: string, turnId: string): Promise<Turn> {
  return getJson<Turn>(`/api/v1/sessions/${sessionId}/turns/${turnId}`);
}
