import { useCallback, useEffect, useReducer, useRef } from 'react';

import { createSession } from '../../api/endpoints/sessions';
import { askQuestion } from '../../api/endpoints/turns';
import { toProblem } from '../../api/http';
import type { Problem, Profile } from '../../api/types';
import { initialState, tutorReducer } from './turnMachine';

const STREAM_CUT: Problem = {
  type: 'urn:ai-tutor:error:stream-cut',
  title: 'The answer stopped',
  status: 0,
  code: 'STREAM_CUT',
  detail: 'The answer stopped before it was finished.',
  hint: 'Please ask again.',
};

/** Runs a conversation's turns: asks over the answer stream, and stops on request. */
export function useTurn(profile: Profile) {
  const [state, dispatch] = useReducer(tutorReducer, initialState);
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
        sessionId.current ??= (await createSession(profile)).session_id;
        let ended = false;
        const turn = { question, input_mode: 'text' } as const;
        for await (const event of askQuestion(sessionId.current, turn, controller.signal)) {
          dispatch(event);
          ended = event.type === 'answer.completed' || event.type === 'error';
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
