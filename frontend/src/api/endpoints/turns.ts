import { send } from '../http';
import { readEvents } from '../sse';
import type {
  AnswerCompletedEvent,
  AnswerDeltaEvent,
  AnswerProvisionalEvent,
  AnswerRetractEvent,
  AnswerWithdrawnEvent,
  PersonalDetailsEvent,
  Problem,
  RetrievalCompletedEvent,
  SupportCardEvent,
  TurnCreate,
  TurnStartedEvent,
} from '../types';

/** The answer stream's events (03 §3), named as on the wire. */
export type TurnEvent =
  | { type: 'turn.started'; data: TurnStartedEvent }
  | { type: 'retrieval.completed'; data: RetrievalCompletedEvent }
  | { type: 'answer.delta'; data: AnswerDeltaEvent }
  | { type: 'answer.provisional'; data: AnswerProvisionalEvent }
  | { type: 'answer.retract'; data: AnswerRetractEvent }
  | { type: 'answer.completed'; data: AnswerCompletedEvent }
  // The guardrails' events (docs/architecture/Guardrails for Online Answers.md, 5).
  | { type: 'support.card'; data: SupportCardEvent }
  | { type: 'personal_details.noted'; data: PersonalDetailsEvent }
  | { type: 'answer.withdrawn'; data: AnswerWithdrawnEvent }
  | { type: 'error'; data: Problem };

const TURN_EVENTS = new Set<string>([
  'turn.started',
  'retrieval.completed',
  'answer.delta',
  'answer.provisional',
  'answer.retract',
  'answer.completed',
  'support.card',
  'personal_details.noted',
  'answer.withdrawn',
  'error',
]);

/** Gets the model ready for the student's next new chat, so its first answer starts as quickly
 * as the next ones. Resolves once the model is ready. */
export async function primeTutor(profileId: string): Promise<void> {
  await send(`/api/v2/profiles/${profileId}/prime`, { method: 'POST' });
}

/** Asks a question and yields the answer's events as they arrive. Abort `signal` to stop it. */
export async function* askQuestion(
  profileId: string,
  sessionId: string | null,
  // keep_pages, practice_answer, practice_turn_id and simplify_turn_id default on the backend.
  turn: Omit<TurnCreate, 'keep_pages' | 'practice_answer' | 'practice_turn_id' | 'simplify_turn_id'> &
    Partial<Pick<TurnCreate, 'keep_pages' | 'practice_answer' | 'practice_turn_id' | 'simplify_turn_id'>>,
  signal: AbortSignal,
): AsyncGenerator<TurnEvent> {
  const path = sessionId
    ? `/api/v2/profiles/${profileId}/sessions/${sessionId}/turns`
    : `/api/v2/profiles/${profileId}/turns`;
  const response = await send(path, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      'X-AI-Tutor-Provisional': '1',
    },
    body: JSON.stringify(turn),
    signal,
  });
  if (!response.body) throw new Error('The answer stream has no body.');

  for await (const { event, data } of readEvents(response.body)) {
    // Clients ignore event types they don't know (03 §1).
    if (TURN_EVENTS.has(event)) yield { type: event, data: JSON.parse(data) } as TurnEvent;
  }
}
