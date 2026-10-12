// Dummy chat history until tutor-api serves it. The data is shaped exactly as the API returns it,
// so swapping in the real calls changes only where it comes from:
//   MOCK_SESSIONS  GET /api/v1/profiles/{profile_id}/sessions  -> { sessions: Session[] }
//   MOCK_TURNS     GET /api/v1/sessions/{session_id}/turns     -> { turns: Turn[] }
// Delete this file, and its imports, once the history comes from the backend.
import type { Session, Source, Turn } from '@/api/types';

import type { ChatSummary, Exchange, Student } from './chatTypes';
import { toExchange, toSummary } from './history';

export const MOCK_STUDENT: Student = { name: 'Bright Dolphin', emoji: '🐬', tint: 'pink-tint' };

/** The one profile on the dummy profile pages; its chats are the ones below. */
export const MOCK_PROFILE_ID = 'e4b7c2a19f3d4e6b8a0c5d7f9e1b3a26';

const COMPASS = '5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e';
const PENCIL = '3b8e1f0a6c2d4e9b8a7f5c3d1e0b2a4c';
const CONSTITUTION = '7c1d9e3f5a2b4c6d8e0f1a3b5c7d9e2f';

const CONSTITUTION_QUESTION =
  'Who wrote the Indian constitution and what are the fundamental duties of every citizen';

/** Where in the textbook an answer came from, shown under it as "From your textbook". */
const MAGNETISM: Source = {
  book_id: 'cbse-2026-g10-science',
  title: 'Science, Class 10',
  grade: 10,
  subject: 'science',
  chapter: 'Magnetic Effects of Electric Current',
  heading: 'Magnetic field and field lines',
  page_start: 196,
  page_end: 197,
  library: 'curated',
  distance: 0.21,
};

const LIGHT: Source = {
  book_id: 'cbse-2026-g10-science',
  title: 'Science, Class 10',
  grade: 10,
  subject: 'science',
  chapter: 'Light – Reflection and Refraction',
  heading: 'Refraction of light',
  page_start: 148,
  page_end: 148,
  library: 'curated',
  distance: 0.18,
};

function session(
  session_id: string,
  preview: string,
  turn_count: number,
  created_at: string,
  updated_at: string,
): Session {
  return {
    session_id,
    profile: { grade: 10, subject: 'science', display_name: null },
    language: 'en-IN',
    turn_count,
    preview,
    created_at,
    updated_at,
  };
}

/** The profile's chats, most recently active first, as the sidebar lists them. */
export const MOCK_SESSIONS: Session[] = [
  session(COMPASS, 'Why does a compass needle move near a wire carrying current?', 2,
    '2026-10-10T09:00:00Z', '2026-10-10T09:02:30Z'),
  session(PENCIL, 'Why does a pencil look bent in water?', 1,
    '2026-10-09T15:20:00Z', '2026-10-09T15:20:12Z'),
  session(CONSTITUTION, CONSTITUTION_QUESTION, 1, '2026-10-08T11:45:00Z', '2026-10-08T11:45:03Z'),
];

/** Each chat's questions and answers, oldest first. */
export const MOCK_TURNS: Record<string, Turn[]> = {
  [COMPASS]: [
    {
      turn_id: '1a2b3c4d5e6f40718293a4b5c6d7e8f9',
      session_id: COMPASS,
      seq: 1,
      question: 'Why does a compass needle move near a wire carrying current?',
      input_mode: 'voice',
      status: 'completed',
      answer:
        'A wire carrying current makes a magnetic field around it. A compass needle is a small magnet, so it turns to line up with that field.\n\nIf you reverse the current, the field reverses and the needle swings the other way.',
      sources: [MAGNETISM],
      model: 'qwen3.5:2b-q4_K_M',
      usage: { prompt_tokens: 812, completion_tokens: 64 },
      timings: { retrieval_ms: 42, prefill_ms: 610, ttft_ms: 655, total_ms: 2380 },
      created_at: '2026-10-10T09:00:00Z',
      completed_at: '2026-10-10T09:00:03Z',
    },
    {
      // Stopped by the student partway through, so the answer is cut short.
      turn_id: '2b3c4d5e6f7a4182a3b4c5d6e7f8091a',
      session_id: COMPASS,
      seq: 2,
      question: 'What happens if I make the current stronger?',
      input_mode: 'text',
      status: 'cancelled',
      answer: 'A stronger current makes a stronger',
      sources: [MAGNETISM],
      model: 'qwen3.5:2b-q4_K_M',
      usage: null,
      timings: null,
      created_at: '2026-10-10T09:02:28Z',
      completed_at: '2026-10-10T09:02:30Z',
    },
  ],
  [PENCIL]: [
    {
      turn_id: '3c4d5e6f7a8b4293b4c5d6e7f8091a2b',
      session_id: PENCIL,
      seq: 1,
      question: 'Why does a pencil look bent in water?',
      input_mode: 'voice',
      status: 'completed',
      answer:
        'Light bends when it passes from water into air, because it travels at different speeds in the two. This bending is called refraction.\n\nThe light from the part of the pencil under water reaches your eye along a bent path, so that part looks like it is in a different place.',
      sources: [LIGHT],
      model: 'qwen3.5:2b-q4_K_M',
      usage: { prompt_tokens: 790, completion_tokens: 71 },
      timings: { retrieval_ms: 38, prefill_ms: 590, ttft_ms: 630, total_ms: 2510 },
      created_at: '2026-10-09T15:20:00Z',
      completed_at: '2026-10-09T15:20:12Z',
    },
  ],
  [CONSTITUTION]: [
    {
      // Nothing in the textbooks was close enough: no sources, and no answer from the model.
      turn_id: '4d5e6f7a8b9c43a4c5d6e7f8091a2b3c',
      session_id: CONSTITUTION,
      seq: 1,
      question: CONSTITUTION_QUESTION,
      input_mode: 'text',
      status: 'completed',
      answer: null,
      sources: [],
      model: 'qwen3.5:2b-q4_K_M',
      usage: null,
      timings: { retrieval_ms: 40, prefill_ms: 0, ttft_ms: 0, total_ms: 40 },
      created_at: '2026-10-08T11:45:00Z',
      completed_at: '2026-10-08T11:45:03Z',
    },
  ],
};

/** The sidebar's chats, from the history list. */
export const MOCK_CHATS: ChatSummary[] = MOCK_SESSIONS.map(toSummary);

/** A chat from the history, with what was asked in it. */
export function findMockChat(id: string): { id: string; exchanges: Exchange[] } | undefined {
  const turns = MOCK_TURNS[id];
  return turns && { id, exchanges: turns.map(toExchange) };
}
