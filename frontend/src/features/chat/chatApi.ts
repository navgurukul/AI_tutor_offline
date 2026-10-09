import { postJson, send } from '@/api/httpClient';
import { paths } from '@/api/paths';
import { readEvents } from '@/api/sse';
import type {
  AnswerCompletedEvent,
  AnswerDeltaEvent,
  Problem,
  Profile,
  RetrievalCompletedEvent,
  Session,
  TurnCreate,
  TurnStartedEvent,
} from '@/api/types';

export function createSession(profile: Profile): Promise<Session> {
  return postJson<Session>(paths.sessions, { profile });
}

/** Each answer-stream event (03 §3), named as on the wire, with its data. */
interface TurnEventData {
  'turn.started': TurnStartedEvent;
  'retrieval.completed': RetrievalCompletedEvent;
  'answer.delta': AnswerDeltaEvent;
  'answer.completed': AnswerCompletedEvent;
  error: Problem;
}

export type TurnEvent = {
  [Type in keyof TurnEventData]: { type: Type; data: TurnEventData[Type] };
}[keyof TurnEventData];

// A Record, so the compiler insists every event above is listed here too.
const TURN_EVENTS: Record<TurnEvent['type'], true> = {
  'turn.started': true,
  'retrieval.completed': true,
  'answer.delta': true,
  'answer.completed': true,
  error: true,
};

function isTurnEvent(event: string): event is TurnEvent['type'] {
  return Object.hasOwn(TURN_EVENTS, event);
}

/** Asks a question and yields the answer's events as they arrive. Abort `signal` to stop it. */
export async function* askQuestion(
  sessionId: string,
  turn: TurnCreate,
  signal: AbortSignal,
): AsyncGenerator<TurnEvent> {
  const response = await send(paths.turns(sessionId), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify(turn),
    signal,
  });
  if (!response.body) throw new Error('The answer stream has no body.');

  for await (const { event, data } of readEvents(response.body)) {
    // Clients ignore event types they don't know (03 §1).
    if (isTurnEvent(event)) yield { type: event, data: JSON.parse(data) } as TurnEvent;
  }
}
