import { describe, expect, it } from 'vitest';
import type { Source } from '../../api/types';
import { exampleQuestion, interestFor, placeIn, sinceText } from './learnText';

const source = (subject: string | null, chapter: string | null): Source => ({
  book_id: 'cbse-2024-g9-science',
  title: 'Science',
  grade: 9,
  subject,
  chapter,
  heading: 'Inertia',
  page_start: 116,
  page_end: 116,
  library: 'curated',
  distance: 0.3,
});

describe('example chips', () => {
  it('take turns through the interests, one per answer', () => {
    expect([0, 1, 2].map((n) => interestFor(['cricket', 'cooking'], n))).toEqual([
      'cricket',
      'cooking',
      'cricket',
    ]);
    expect(interestFor([], 3)).toBeUndefined();
  });

  it('point back at the answer, so the tutor keeps to its topic', () => {
    expect(exampleQuestion('video games')).toBe('Give me an example of this from video games.');
    expect(exampleQuestion('plants')).toBe('Give me an example of this from plants and farming.');
    expect(exampleQuestion()).toBe('Give me an example of this.');
  });
});

describe('welcome back', () => {
  const now = new Date(2026, 10, 19, 18, 0).getTime();

  it('says when the chat was last used as a person would', () => {
    expect(sinceText(new Date(2026, 10, 19, 9, 0).getTime(), now)).toBe('earlier today');
    expect(sinceText(new Date(2026, 10, 18, 22, 0).getTime(), now)).toBe('yesterday');
    expect(sinceText(new Date(2026, 10, 15, 12, 0).getTime(), now)).toBe('4 days ago');
    expect(sinceText(new Date(2026, 10, 9, 12, 0).getTime(), now)).toBe('last week');
    expect(sinceText(new Date(2026, 8, 1).getTime(), now)).toBe('a while ago');
  });

  it('names the subject and chapter the chat was in', () => {
    expect(placeIn(source('social-science', 'Chapter 3'))).toBe('Social Science, Chapter 3');
    expect(placeIn(source('science', null))).toBe('Science');
    expect(placeIn(source('science', 'Force and Laws of Motion'))).toBe(
      'Science, Force and Laws of Motion',
    );
    expect(placeIn(null)).toBe('');
  });
});
