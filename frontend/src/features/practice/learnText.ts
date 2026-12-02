// The words of the learning features: the interests a student can pick, the questions the
// answer chips send, and the welcome back. All of it is made here, never by a model, so it is
// the same offline and online.
import type { Source } from '../../api/types';

export interface InterestOption {
  // As saved and as the tutor reads it: "cricket".
  value: string;
  label: string;
  emoji: string;
}

export const INTEREST_OPTIONS: InterestOption[] = [
  { value: 'cricket', label: 'Cricket', emoji: '🏏' },
  { value: 'football', label: 'Football', emoji: '⚽' },
  { value: 'kabaddi', label: 'Kabaddi', emoji: '🤼' },
  { value: 'badminton', label: 'Badminton', emoji: '🏸' },
  { value: 'drawing', label: 'Drawing', emoji: '🎨' },
  { value: 'cooking', label: 'Cooking', emoji: '🍳' },
  { value: 'music', label: 'Music', emoji: '🎵' },
  { value: 'dance', label: 'Dance', emoji: '💃' },
  { value: 'video games', label: 'Video games', emoji: '🎮' },
  { value: 'animals', label: 'Animals', emoji: '🐾' },
  { value: 'space', label: 'Space', emoji: '🚀' },
  { value: 'movies', label: 'Movies', emoji: '🎬' },
  { value: 'plants', label: 'Plants and farming', emoji: '🌱' },
  { value: 'cycling', label: 'Cycling', emoji: '🚲' },
  { value: 'reading', label: 'Reading stories', emoji: '📚' },
];

// The backend keeps at most five.
export const MAX_INTERESTS = 5;

/** How an interest reads in a sentence: its label if it is one of ours, else as typed. */
export function interestLabel(value: string): string {
  return INTEREST_OPTIONS.find((option) => option.value === value)?.label.toLowerCase() ?? value;
}

/** The interest the next example chip uses. It turns with each answer, so one hobby is not
 * used for every example. */
export function interestFor(interests: string[], answerCount: number): string | undefined {
  if (interests.length === 0) return undefined;
  return interests[answerCount % interests.length];
}

// Each question points back at the answer ("this"), so the tutor treats it as a follow-up and
// keeps to the same topic and textbook pages.
export function exampleQuestion(interest?: string): string {
  return interest
    ? `Give me an example of this from ${interestLabel(interest)}.`
    : 'Give me an example of this.';
}

export const MORE_QUESTION = 'Tell me more about this.';
export const ANOTHER_WAY_QUESTION = 'Can you explain this in a different way?';
export const RECAP_QUESTION = 'Can you give me a short recap of this?';

export function explainWordQuestion(word: string): string {
  return `What does ${word} mean here? Explain it simply.`;
}

const HOUR = 60 * 60 * 1000;
const DAY = 24 * HOUR;

// A chat reopened within this long is still the same sitting: no welcome back.
export const WELCOME_BACK_AFTER_MS = 30 * 60 * 1000;

/** When the chat was last used, as a person would say it. */
export function sinceText(then: number, now: number = Date.now()): string {
  const gap = Math.max(0, now - then);
  const today = new Date(now);
  today.setHours(0, 0, 0, 0);
  if (then >= today.getTime()) return 'earlier today';
  if (then >= today.getTime() - DAY) return 'yesterday';
  const days = Math.round(gap / DAY);
  if (days < 7) return `${days} days ago`;
  if (days < 14) return 'last week';
  return 'a while ago';
}

/** Where in the books a source is, as "Science, Chapter 8"; "" if nothing is known. */
export function placeIn(source?: Source | null): string {
  if (!source) return '';
  const subject = source.subject
    ? source.subject
        .split('-')
        .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
        .join(' ')
    : '';
  const chapter = (source.chapter ?? '').trim().replace(/^(?:chapter|ch\.?)\s*/i, '');
  // Some books number their chapters, others name them: "Chapter 8", or "Force and Laws of Motion".
  const named = /^\d/.test(chapter) ? `Chapter ${chapter}` : chapter;
  return [subject, named].filter(Boolean).join(', ');
}
