import { describe, expect, it } from 'vitest';
import { countAnswerWords, hasDevanagari, parseAnswer } from './answerText';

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

  it('finds Hindi letters, alone or among English words', () => {
    expect(hasDevanagari('अपवर्तन क्या है?')).toBe(true);
    expect(hasDevanagari('V = IR का मतलब')).toBe(true);
    expect(hasDevanagari('Refraction kya hota hai?')).toBe(false);
  });
});
