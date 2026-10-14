import { getJson } from '../httpClient';
import type { Session, SessionList, Turn, TurnList } from '../types';

/** A student's chats, most recently active first. */
export function listProfileSessions(profileId: string, limit = 50, offset = 0): Promise<SessionList> {
  return getJson<SessionList>(`/api/v2/profiles/${profileId}/sessions?limit=${limit}&offset=${offset}`);
}

export function getSession(profileId: string, sessionId: string): Promise<Session> {
  return getJson<Session>(`/api/v2/profiles/${profileId}/sessions/${sessionId}`);
}

/** A chat's questions and answers, oldest first. */
export function listTurns(profileId: string, sessionId: string, limit = 100, offset = 0): Promise<TurnList> {
  return getJson<TurnList>(
    `/api/v2/profiles/${profileId}/sessions/${sessionId}/turns?limit=${limit}&offset=${offset}`,
  );
}

export function getTurn(profileId: string, sessionId: string, turnId: string): Promise<Turn> {
  return getJson<Turn>(`/api/v2/profiles/${profileId}/sessions/${sessionId}/turns/${turnId}`);
}
