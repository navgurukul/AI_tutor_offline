// Dummy data for the sidebar until tutor-api serves the chat history. Delete this file, and its
// imports, once the history comes from the backend through chatApi.ts.
import type { Source } from '@/api/types';

import type { ChatSummary, Exchange, Student } from './chatTypes';

/** A chat from the history, with what was asked in it. */
export interface MockChat extends ChatSummary {
  exchanges: Exchange[];
}

export const MOCK_STUDENT: Student = { name: 'Bright Dolphin', emoji: '🐬', tint: 'pink-tint' };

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

/** Newest first, as the sidebar lists them. */
export const MOCK_CHATS: MockChat[] = [
  {
    id: '5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e',
    title: 'Why does a compass needle move near a wire?',
    exchanges: [
      {
        question: 'Why does a compass needle move near a wire carrying current?',
        answer:
          'A wire carrying current makes a magnetic field around it. A compass needle is a small magnet, so it turns to line up with that field.\n\nIf you reverse the current, the field reverses and the needle swings the other way.',
        sources: [MAGNETISM],
        status: 'done',
      },
      {
        question: 'What happens if I make the current stronger?',
        answer: 'A stronger current makes a stronger',
        sources: [MAGNETISM],
        status: 'stopped',
      },
    ],
  },
  {
    id: '3b8e1f0a6c2d4e9b8a7f5c3d1e0b2a4c',
    title: 'Why does a pencil look bent in water?',
    exchanges: [
      {
        question: 'Why does a pencil look bent in water?',
        answer:
          'Light bends when it passes from water into air, because it travels at different speeds in the two. This bending is called refraction.\n\nThe light from the part of the pencil under water reaches your eye along a bent path, so that part looks like it is in a different place.',
        sources: [LIGHT],
        status: 'done',
      },
    ],
  },
  {
    id: '7c1d9e3f5a2b4c6d8e0f1a3b5c7d9e2f',
    title: 'Who wrote the Indian constitution and what are the fundamental duties of every citizen',
    exchanges: [
      {
        question:
          'Who wrote the Indian constitution and what are the fundamental duties of every citizen',
        answer: '',
        sources: [],
        status: 'done',
      },
    ],
  },
];

export function findMockChat(id: string): MockChat | undefined {
  return MOCK_CHATS.find((chat) => chat.id === id);
}
