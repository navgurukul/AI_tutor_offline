import { describe, expect, it } from 'vitest';

import type { Session, Turn } from '@/api/types';

import { toExchange, toSummary } from './history';

const TURN: Turn = {
  turn_id: '9a1e7c3b5d2f4a6e8c0b1d3f5a7e9c2b',
  session_id: '5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e',
  seq: 1,
  question: 'What is inertia?',
  input_mode: 'voice',
  status: 'completed',
  answer: 'Inertia keeps things as they are.',
  sources: [],
  model: 'fake',
  created_at: '2026-10-10T09:00:00Z',
};

describe('toExchange', () => {
  it('shows a completed turn as done', () => {
    expect(toExchange(TURN)).toEqual({
      question: 'What is inertia?',
      answer: 'Inertia keeps things as they are.',
      sources: [],
      status: 'done',
    });
  });

  it('shows how an unfinished turn ended', () => {
    expect(toExchange({ ...TURN, status: 'cancelled', answer: 'Inertia' }).status).toBe('stopped');
    expect(toExchange({ ...TURN, status: 'failed', answer: null })).toMatchObject({
      status: 'failed',
      answer: '',
    });
    // Still streaming when the backend stopped: it can never finish now.
    expect(toExchange({ ...TURN, status: 'streaming' }).status).toBe('stopped');
  });
});

describe('toSummary', () => {
  const SESSION: Session = {
    session_id: TURN.session_id,
    profile: { grade: 9, subject: 'science' },
    language: 'en-IN',
    turn_count: 1,
    preview: '  What is\ninertia? ',
    created_at: '2026-10-10T09:00:00Z',
    updated_at: '2026-10-10T09:00:00Z',
  };

  it('names a chat by its first question, on one line', () => {
    expect(toSummary(SESSION)).toEqual({ id: TURN.session_id, title: 'What is inertia?' });
  });

  it('never leaves a row blank', () => {
    expect(toSummary({ ...SESSION, preview: null }).title).toBe('New chat');
  });
});
