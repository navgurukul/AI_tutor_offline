import type { Problem } from '@/api/types';

import type { TurnEvent } from './chatApi';
import type { Exchange, Phase } from './chatTypes';

export interface TutorState {
  phase: Phase;
  exchanges: Exchange[];
  /** Shown in a banner. Errors are not a phase: the turn goes back to idle (04 §4). */
  error: Problem | null;
}

export type TutorAction =
  | TurnEvent
  | { type: 'asked'; question: string }
  | { type: 'stopped' }
  | { type: 'failed'; problem: Problem }
  | { type: 'dismissed' };

export const initialState: TutorState = { phase: 'idle', exchanges: [], error: null };

export function tutorReducer(state: TutorState, action: TutorAction): TutorState {
  switch (action.type) {
    case 'asked':
      if (state.phase !== 'idle') return state;
      return {
        phase: 'thinking',
        error: null,
        exchanges: [
          ...state.exchanges,
          { question: action.question, answer: '', sources: null, status: 'waiting' },
        ],
      };
    case 'dismissed':
      return { ...state, error: null };
  }

  // The rest belong to the running turn. Events that arrive after a stop are dropped.
  if (state.phase === 'idle') return state;
  switch (action.type) {
    case 'turn.started':
      return state;
    case 'retrieval.completed':
      return updateLast(state, () => ({ sources: action.data.sources }));
    case 'answer.delta':
      return {
        ...updateLast(state, (last) => ({ answer: last.answer + action.data.text, status: 'streaming' })),
        phase: 'answering',
      };
    case 'answer.completed':
      return finish(state, { answer: action.data.answer, status: 'done' });
    case 'stopped':
      return finish(state, { status: 'stopped' });
    case 'error':
      return { ...finish(state, { status: 'failed' }), error: action.data };
    case 'failed':
      return { ...finish(state, { status: 'failed' }), error: action.problem };
  }
}

function updateLast(state: TutorState, change: (last: Exchange) => Partial<Exchange>): TutorState {
  const last = state.exchanges.at(-1);
  if (!last) return state;
  return { ...state, exchanges: [...state.exchanges.slice(0, -1), { ...last, ...change(last) }] };
}

function finish(state: TutorState, change: Partial<Exchange>): TutorState {
  return { ...updateLast(state, () => change), phase: 'idle' };
}
