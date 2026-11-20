import { describe, expect, it } from 'vitest';
import { splitPractice } from './practiceText';

describe('splitPractice', () => {
  it('splits off the practice question the answer ends with', () => {
    expect(
      splitPractice('Inertia resists change.\n\nPractice question: Which has more inertia, a cat or an elephant?'),
    ).toEqual({
      body: 'Inertia resists change.',
      question: 'Which has more inertia, a cat or an elephant?',
    });
  });

  it('reads the headed form models write too', () => {
    expect(splitPractice('Text.\n\n**Quick Practice Question:**\nWhy do we jerk forward? 🎯').question).toBe(
      'Why do we jerk forward? 🎯',
    );
  });

  it('cuts off an answer the model gave away, so the student never sees it', () => {
    expect(
      splitPractice('Text.\n\n**Practice question:**\nWhat is its state at the top? (Short answer: **at rest**)')
        .question,
    ).toBe('What is its state at the top?');
  });

  it('leaves an answer alone when the question is not its last paragraph, or not a question', () => {
    const later = 'Practice question: Why?\n\nMore text after it.';
    expect(splitPractice(later)).toEqual({ body: later, question: null });
    expect(splitPractice('Practice question: try it yourself.').question).toBeNull();
    expect(splitPractice('No question here.').question).toBeNull();
  });
});
