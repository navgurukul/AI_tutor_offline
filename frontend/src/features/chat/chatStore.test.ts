import { describe, expect, it } from 'vitest';

import type { Source, SupportCard, Turn } from '../../api/types';
import { turnMessages } from './chatStore';

const SOURCE = {
  chunk_id: 'c1',
  book_id: 'cbse-2024-g9-english',
  title: 'Class 9 English (Kaveri), Ch 6: Twin Melodies',
  grade: 9,
  subject: 'english',
  chapter: '6',
  heading: null,
  page_start: 71,
  page_end: 71,
  distance: 0.14,
} as unknown as Source;

const CARD = {
  language: 'en',
  title: "You don't have to face this alone",
  message: 'Please talk to someone who can help.',
  helplines: [],
  spoken: 'Please talk to someone who can help.',
} as unknown as SupportCard;

function turn(guardrail: Turn['guardrail']): Turn {
  return {
    turn_id: 't1',
    session_id: 's1',
    profile_id: 'p1',
    seq: 1,
    question: 'nobody would even notice if I was gone',
    input_mode: 'text',
    subject: null,
    class_level: 9,
    status: 'completed',
    answer: "I'm really glad you told me. Please talk to an adult you trust.",
    sources: [SOURCE],
    model: 'openai_compat:deepseek-flash',
    created_at: '2026-12-01T05:59:22Z',
    completed_at: '2026-12-01T05:59:29Z',
    guardrail,
    support_card: guardrail ? CARD : null,
  } as Turn;
}

function answerOf(t: Turn) {
  const answer = turnMessages(t)[1];
  if (!answer) throw new Error('the turn has no answer message');
  return answer;
}

describe('turnMessages', () => {
  it('shows no pages under a reply with the support card, so no questions to ask next', () => {
    // An older turn may still have them stored (demo of 1 Dec 2026: a poem under distress).
    const answer = answerOf(turn('distress_card'));

    expect(answer.supportCardAfter).toEqual(CARD);
    expect(answer.source).toBeUndefined();
    expect(answer.rawSources).toBeUndefined();
  });

  it('keeps the pages of an ordinary answer', () => {
    const answer = answerOf(turn(null));

    expect(answer.supportCardAfter).toBeUndefined();
    expect(answer.source?.label).toContain('Class 9');
    expect(answer.rawSources).toEqual([SOURCE]);
  });

  it('preserves practiceTurnId on both question and answer messages when set on a Turn', () => {
    const t: Turn = {
      ...turn(null),
      turn_id: 't2',
      question: 'My answer: inertia',
      answer: 'Inertia keeps an object at rest unless acted on by a force.',
      practice_turn_id: 't1',
    };

    const msgs = turnMessages(t);
    expect(msgs[0]?.practiceTurnId).toBe('t1');
    expect(msgs[1]?.practiceTurnId).toBe('t1');
  });
});
