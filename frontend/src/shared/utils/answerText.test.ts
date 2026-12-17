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
    expect(countAnswerWords('Before:\n\n```math\n∑F=0 ⟹ v=constant\n```\n\nAfter.')).toBe(3);
    expect(countAnswerWords('Before \\\\(E = mc^2\\\\) after')).toBe(3);
  });

  it('counts currency values as spoken visible words', () => {
    expect(countAnswerWords('$20 ($5 less than before)')).toBe(7);
    expect(countAnswerWords('$12.50')).toBe(5);
    expect(countAnswerWords('$5')).toBe(2);
    expect(countAnswerWords('$7.50')).toBe(5);
    expect(countAnswerWords('It costs $5 today.')).toBe(5);
  });

  it('counts numeric formulas as one visible formula expression', () => {
    expect(countAnswerWords('$0.5$')).toBe(1);
    expect(countAnswerWords('$12.50$')).toBe(1);
    expect(countAnswerWords('$45°$')).toBe(1);
    expect(countAnswerWords('Before $0.5$ and $12.50$ after $45°$')).toBe(6);
  });

  it('weights numeric formula and currency segments consistently with audio', () => {
    const segments = [
      { kind: 'text' as const, visible: '$5', spoken: 'five dollars' },
      { kind: 'formula' as const, visible: '$0.5$', spoken: 'zero point five' },
      { kind: 'text' as const, visible: 'today', spoken: 'today' },
    ];
    expect(countAnswerWords('$5')).toBe(2);
    expect(countAnswerWords('$0.5$')).toBe(1);
    expect(playbackSegmentIndex(0, segments, 10000, 0)).toBe(0);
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

  it('does not count Markdown syntax as displayed words after a formula', () => {
    const segments = [
      { kind: 'text' as const, visible: '## What is **force**?\n- It is', spoken: 'What is force? It is' },
      { kind: 'formula' as const, visible: '$F = ma$', spoken: 'F equals m times a' },
      { kind: 'text' as const, visible: '\n- the result.', spoken: 'the result.' },
    ];

    // Heading/list syntax is ignored, and the final prose advances from its true index.
    expect(playbackSegmentIndex(0, segments, 10000, 9500)).toBe(7);
  });

  it('allocates audio progress by spoken-word length instead of equal token slots', () => {
    const segments = [
      {
        kind: 'text' as const,
        visible: 'An extraordinary phenomenon appears.',
        spoken: 'An extraordinary phenomenon appears.',
      },
    ];

    expect(playbackSegmentIndex(0, segments, 10000, 1000)).toBe(0);
    expect(playbackSegmentIndex(0, segments, 10000, 3000)).toBe(1);
    expect(playbackSegmentIndex(0, segments, 10000, 8000)).toBe(3);
  });

  it('holds the word when playback is before or has not begun', () => {
    const segments = [
      { kind: 'text' as const, visible: 'A sentence.', spoken: 'A sentence.' },
    ];

    expect(playbackSegmentIndex(12, segments, 0, 0)).toBe(12);
    expect(playbackSegmentIndex(12, segments, 1000, 0)).toBe(12);
  });
});
