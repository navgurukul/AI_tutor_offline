import { describe, expect, it } from 'vitest';

import type { Problem, Source } from '../../api/types';
import { initialState, tutorReducer, type TutorAction, type TutorState } from './turnMachine';

const SOURCE: Source = {
  book_id: 'cbse-2026-g10-science',
  title: 'Science, Class 10',
  grade: 10,
  subject: 'science',
  heading: 'Magnetic field and field lines',
  page_start: 196,
  page_end: 197,
  library: 'curated',
  distance: 0.21,
};

const PROBLEM: Problem = {
  type: 'urn:ai-tutor:error:llm-timeout',
  title: 'The model stopped responding',
  status: 504,
  code: 'LLM_TIMEOUT',
  detail: 'The tutor stopped answering.',
  hint: 'Please ask again.',
};

const ASKED: TutorAction = { type: 'asked', question: 'Why does a compass needle move?' };
const RETRIEVED: TutorAction = {
  type: 'retrieval.completed',
  data: { sources: [SOURCE], context_chars: 912, retrieval_ms: 64, follow_up: false },
};
const delta = (text: string): TutorAction => ({ type: 'answer.delta', data: { text } });
const COMPLETED: TutorAction = {
  type: 'answer.completed',
  data: {
    turn_id: '9a1e7c3b5d2f4a6e8c0b1d3f5a7e9c2b',
    answer: 'A wire carrying current makes a magnetic field.',
    finish_reason: 'stop',
    usage: {},
    timings: {},
  },
};

const run = (...actions: TutorAction[]): TutorState => actions.reduce(tutorReducer, initialState);
const last = (state: TutorState) => state.exchanges.at(-1);

describe('tutorReducer', () => {
  it('idle → thinking when a question is sent', () => {
    const state = run(ASKED);

    expect(state.phase).toBe('thinking');
    expect(last(state)).toEqual({
      question: 'Why does a compass needle move?',
      answer: '',
      sources: null,
      status: 'waiting',
    });
  });

  it('keeps the sources that retrieval found', () => {
    const state = run(ASKED, RETRIEVED);

    expect(state.phase).toBe('thinking');
    expect(last(state)?.sources).toEqual([SOURCE]);
  });

  it('thinking → answering on the first answer.delta, which starts the text', () => {
    const state = run(ASKED, RETRIEVED, delta('A wire'), delta(' carrying'));

    expect(state.phase).toBe('answering');
    expect(last(state)).toMatchObject({ answer: 'A wire carrying', status: 'streaming' });
  });

  it('answering → idle on answer.completed, keeping its full answer', () => {
    const state = run(ASKED, RETRIEVED, delta('A wire'), COMPLETED);

    expect(state.phase).toBe('idle');
    expect(last(state)).toMatchObject({
      answer: 'A wire carrying current makes a magnetic field.',
      status: 'done',
    });
  });

  it('answering → idle when the student stops, keeping what was written', () => {
    const state = run(ASKED, delta('A wire'), { type: 'stopped' });

    expect(state.phase).toBe('idle');
    expect(last(state)).toMatchObject({ answer: 'A wire', status: 'stopped' });
  });

  it('thinking → idle on an error event, with the problem in the banner', () => {
    const state = run(ASKED, { type: 'error', data: PROBLEM });

    expect(state.phase).toBe('idle');
    expect(last(state)?.status).toBe('failed');
    expect(state.error).toEqual(PROBLEM);
  });

  it('thinking → idle when the request fails, with the problem in the banner', () => {
    const state = run(ASKED, { type: 'failed', problem: PROBLEM });

    expect(state.phase).toBe('idle');
    expect(last(state)?.status).toBe('failed');
    expect(state.error).toEqual(PROBLEM);
  });

  it('ignores a second question while a turn is running', () => {
    const state = run(ASKED, delta('A wire'), { type: 'asked', question: 'Another one?' });

    expect(state.exchanges).toHaveLength(1);
    expect(state.phase).toBe('answering');
  });

  it('drops events that arrive after the turn ended', () => {
    const stopped = run(ASKED, delta('A wire'), { type: 'stopped' });

    expect(tutorReducer(stopped, delta(' carrying'))).toBe(stopped);
    expect(tutorReducer(stopped, COMPLETED)).toBe(stopped);
  });

  it('clears the banner on the next question or when dismissed', () => {
    const failed = run(ASKED, { type: 'failed', problem: PROBLEM });

    expect(tutorReducer(failed, { type: 'dismissed' }).error).toBeNull();
    expect(tutorReducer(failed, ASKED).error).toBeNull();
  });
});
