import { useCallback, useEffect, useReducer, useRef } from 'react';

import { ApiError, toProblem } from '@/api/httpClient';
import { STREAM_CUT } from '@/api/problems';
import type { Profile } from '@/api/types';

import { askQuestion, createSession } from '../chatApi';
import type { Exchange } from '../chatTypes';
import { initialState, tutorReducer } from '../turnMachine';

/**
 * Runs a conversation's turns: asks over the answer stream, and stops on request. `earlier` is
 * what the chat already holds when it opens.
 */
export function useTurn(profile: Profile, earlier: Exchange[] = []) {
  const [state, dispatch] = useReducer(tutorReducer, earlier, (exchanges) => ({
    ...initialState,
    exchanges,
  }));
  const running = useRef<AbortController | null>(null);
  // Made with the first question, so a failure shows in the banner like any other, and an
  // unused conversation stores nothing on the laptop.
  const sessionId = useRef<string | null>(null);

  // Leaving the screen stops the answer, which frees the model for the next question.
  useEffect(() => () => running.current?.abort(), []);

  const ask = useCallback(
    async (question: string) => {
      if (running.current) return;
      const controller = new AbortController();
      running.current = controller;
      dispatch({ type: 'asked', question });
      try {
        const turn = { question, input_mode: 'text' } as const;
        let ended = false;
        for (let attempt = 1; ; attempt++) {
          sessionId.current ??= (await createSession(profile)).session_id;
          try {
            for await (const event of askQuestion(sessionId.current, turn, controller.signal)) {
              dispatch(event);
              ended = event.type === 'answer.completed' || event.type === 'error';
            }
            break;
          } catch (error) {
            // The backend forgets its sessions when it restarts. Start a new one and ask again,
            // once: the question had not been accepted, so nothing was shown for it yet.
            if (attempt === 1 && isSessionGone(error)) {
              sessionId.current = null;
              continue;
            }
            throw error;
          }
        }
        // The stream always ends with answer.completed or error (03 §3); otherwise it was cut.
        if (!ended) dispatch({ type: 'failed', problem: STREAM_CUT });
      } catch (error) {
        dispatch(
          controller.signal.aborted
            ? { type: 'stopped' }
            : { type: 'failed', problem: toProblem(error) },
        );
      } finally {
        running.current = null;
      }
    },
    [profile],
  );

  const stop = useCallback(() => running.current?.abort(), []);
  const dismissError = useCallback(() => dispatch({ type: 'dismissed' }), []);

  return { ...state, ask, stop, dismissError };
}

function isSessionGone(error: unknown): boolean {
  return error instanceof ApiError && error.problem.code === 'SESSION_NOT_FOUND';
}
