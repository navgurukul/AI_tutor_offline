import { describe, expect, it } from 'vitest';
import { countAnswerWords, parseAnswer, playbackSegmentIndex, playbackWordIndex } from './answerText';

describe('answerText utilities', () => {
  it('parses markdown formatting into structured blocks with word indices', () => {
    const text = '## What is Force?\n\nForce is a **push or pull** upon an object.';
    const blocks = parseAnswer(text);
    expect(blocks).toHaveLength(2);
    expect(blocks[0]?.kind).toBe('heading');
    expect(blocks[1]?.kind).toBe('paragraph');
  });

  it('counts the same words as the voice, so the highlight follows the speech', () => {
    const text = '## What is Force?\n\nForce is a **push or pull** upon an object.\n\n- It has a size.';
    const shown = parseAnswer(text)
      .flatMap((block) => block.lines.flat())
      .filter((piece) => piece.word !== undefined);

    expect(countAnswerWords(text)).toBe(shown.length);
    expect(countAnswerWords('## What is Force?')).toBe(3);
  });

  it('keeps generated emojis in the text pieces rendered for the answer', () => {
    const answer = 'Hello! 👋 Welcome to the lesson. ⚡ Today we will learn about energy. 🚀';
    const renderedText = parseAnswer(answer)
      .flatMap((block) => block.lines.flat())
      .map((piece) => piece.text)
      .join('');

    expect(renderedText).toBe(answer);
  });

  it('counts rendered math as one visible speaking segment', () => {
    expect(countAnswerWords('Force $F = ma$ acts now.')).toBe(4);
    expect(countAnswerWords('Before \\\\(E = mc^2\\\\) after')).toBe(3);
  });

  it.each([
    'F_c = \\frac{mv^2}{r}',
    'F_c = m\\omega^2r',
    'v = \\omega r',
    'V = \\frac{q}{4\\pi\\epsilon_0r}',
    '\\Phi_E',
    '\\mu',
    'C_{eff}',
  ])('counts formula %s as one visible segment', (formula) => {
    expect(countAnswerWords(`The formula $${formula}$ follows.`)).toBe(4);
  });

  it('estimates word boundaries from a chunk playback position', () => {
    expect(playbackWordIndex(4, 4000, 0)).toBe(0);
    expect(playbackWordIndex(4, 4000, 1000)).toBe(1);
    expect(playbackWordIndex(4, 4000, 3000)).toBe(3);
  });

  it('maps formula playback to the formula before continuing into prose', () => {
    const segments = [
      { kind: 'text' as const, visible: 'The formula is', spoken: 'The formula is' },
      { kind: 'formula' as const, visible: '$F_c = \\frac{mv^2}{r}$', spoken: 'F subscript c equals m v squared divided by r' },
      { kind: 'text' as const, visible: 'and this explains force.', spoken: 'and this explains force.' },
    ];
    expect(playbackSegmentIndex(0, segments, 10000, 1000)).toBe(1);
    expect(playbackSegmentIndex(0, segments, 10000, 3500)).toBe(3);
    expect(playbackSegmentIndex(0, segments, 10000, 8000)).toBeGreaterThanOrEqual(4);
  });
});
