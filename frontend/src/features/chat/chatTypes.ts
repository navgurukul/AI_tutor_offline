// Shapes the chat screen uses. What comes over the wire is in api/types.ts.
import type { Source } from '@/api/types';

/** Where the turn is. The text-only states of 04 §4; voice adds listening, transcribing, speaking. */
export type Phase = 'idle' | 'thinking' | 'answering';

/** One question and its answer, as shown on screen. */
export interface Exchange {
  question: string;
  answer: string;
  /** Null until retrieval finishes; empty when nothing in the textbooks was close enough. */
  sources: Source[] | null;
  status: 'waiting' | 'streaming' | 'done' | 'stopped' | 'failed';
}

/** A chat in the sidebar's list. */
export interface ChatSummary {
  id: string;
  title: string;
}

/** Who is using the app, as the sidebar shows them. */
export interface Student {
  name: string;
  /** A placeholder avatar until the illustrated ones arrive. */
  emoji: string;
  /** The token behind the avatar, such as `pink-tint`. */
  tint: string;
}
