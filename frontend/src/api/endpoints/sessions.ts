import { getJson, postJson, send } from '../httpClient';
import type {
  LearnResult,
  NextQuestions,
  PracticeHint,
  PracticeHistory,
  PracticeResult,
  Session,
  SessionList,
  Turn,
  TurnList,
} from '../types';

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

/** Your turn: the student's answer to a turn's practice question (empty: only prepare the key).
 * `right` is true only when the backend proved it; false is never "wrong". */
export function answerPractice(
  profileId: string,
  sessionId: string,
  turnId: string,
  question: string,
  answer = '',
): Promise<PracticeResult> {
  return postJson<PracticeResult>(
    `/api/v2/profiles/${profileId}/sessions/${sessionId}/turns/${turnId}/practice`,
    { question, answer },
  );
}

/** What the student said once they saw the right answer. */
export async function selfCheckPractice(profileId: string, attemptId: string, gotIt: boolean): Promise<void> {
  await send(`/api/v2/profiles/${profileId}/practice/${attemptId}/self-check`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ got_it: gotIt }),
  });
}

/** A hint that is right and on topic: the checked answer key's, or a sentence of the book. */
export function practiceHint(
  profileId: string,
  sessionId: string,
  turnId: string,
  question: string,
): Promise<PracticeHint> {
  return postJson<PracticeHint>(
    `/api/v2/profiles/${profileId}/sessions/${sessionId}/turns/${turnId}/practice/hint`,
    { question },
  );
}

/** One or two questions the student could ask next, under this turn's answer. Online only:
 * empty offline, and for an answer that is not done. */
export function nextQuestions(
  profileId: string,
  sessionId: string,
  turnId: string,
): Promise<NextQuestions> {
  return postJson<NextQuestions>(
    `/api/v2/profiles/${profileId}/sessions/${sessionId}/turns/${turnId}/next`,
    {},
  );
}

/** My practice: every practice answer, newest first, with totals. */
export function listPractice(profileId: string, limit = 50, offset = 0): Promise<PracticeHistory> {
  return getJson<PracticeHistory>(`/api/v2/profiles/${profileId}/practice?limit=${limit}&offset=${offset}`);
}

/** What the tutor learned about the student from this question (online only), now in the
 * profile: hobbies and study notes they mentioned. Empty when nothing was learned. */
export function learnFromTurn(profileId: string, sessionId: string, turnId: string): Promise<LearnResult> {
  return postJson<LearnResult>(
    `/api/v2/profiles/${profileId}/sessions/${sessionId}/turns/${turnId}/learn`,
    {},
  );
}
