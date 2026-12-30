import { afterEach, describe, expect, it, vi } from 'vitest';

import type { Source, SupportCard, Turn } from '../../api/types';
import { hydrateChatHistory, turnMessages } from './chatStore';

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

  it('says an answer that used none of the pages it was sent is not from the textbook', () => {
    // "What is inertia?" found only English and Social Science pages, and DeepSeek used none (#139).
    const answer = answerOf({ ...turn(null), sources: [], not_from_books: true });

    expect(answer.notFromBooks).toBe(true);
    expect(answer.source).toBeUndefined();
    expect(answerOf(turn(null)).notFromBooks).toBeUndefined();
  });

  it('shows no book line, but keeps the pages, when the model did not say which it used', () => {
    const answer = answerOf({ ...turn(null), pages_unnamed: true });

    expect(answer.source).toBeUndefined();
    expect(answer.notFromBooks).toBeUndefined();
    expect(answer.rawSources).toEqual([SOURCE]); // the example buttons and next questions stay
  });

  it('never says it under a reply with the support card', () => {
    const answer = answerOf({ ...turn('distress_card'), sources: [], not_from_books: true });

    expect(answer.notFromBooks).toBeUndefined();
  });

  it('preserves practiceTurnId on both question and answer messages when set on a Turn', () => {
    const msgs = turnMessages({
      ...turn(null), turn_id: 't2', question: 'My answer: inertia', answer: 'Inertia.', practice_turn_id: 't1',
    });
    expect(msgs[0]?.practiceTurnId).toBe('t1');
    expect(msgs[1]?.practiceTurnId).toBe('t1');
  });
});

describe('hydrateChatHistory', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('paginates listPractice past 100 attempts so older cards keep their saved self-check result', async () => {
    const page1Attempts = Array.from({ length: 100 }, (_, i) => ({
      attempt_id: `att-recent-${i}`,
      session_id: 'other-session',
      turn_id: `other-turn-${i}`,
      question: 'Q',
      reply: 'R',
      outcome: 'shown',
      self_check: null,
      attempt: 1,
      created_at: '2026-12-10T00:00:00Z',
    }));
    const olderAttempt = {
      attempt_id: 'att-older-101',
      session_id: 's1',
      turn_id: 't1',
      question: 'Needs oxygen?',
      reply: 'yes',
      outcome: 'shown',
      self_check: 'missed',
      attempt: 1,
      created_at: '2026-12-01T00:00:00Z',
    };

    const fetchMock = vi.fn(async (url: string) => {
      if (url.includes('/practice?limit=100&offset=0')) {
        return new Response(JSON.stringify({ attempts: page1Attempts, has_more: true }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/practice?limit=100&offset=100')) {
        return new Response(JSON.stringify({ attempts: [olderAttempt], has_more: false }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/turns?limit=100&offset=0')) {
        return new Response(JSON.stringify({ turns: [{ ...turn(null), answer: 'Inertia.\n\nPractice question: Needs oxygen?' }], has_more: false }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      throw new Error(`Unexpected URL: ${url}`);
    });
    vi.stubGlobal('fetch', fetchMock);

    const hydrated = await hydrateChatHistory('p1', 's1');
    const tutorMsg = hydrated.find((m) => m.role === 'tutor');

    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining('/practice?limit=100&offset=100'), expect.any(Object));
    expect(tutorMsg?.practiceAttempt).toEqual({
      attemptId: 'att-older-101',
      reply: 'yes',
      selfCheck: 'missed',
    });
  });
});
