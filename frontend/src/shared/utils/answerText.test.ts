import { describe, expect, it } from 'vitest';
import { charIndexToWordIndex, extractSpokenWords, parseAnswer } from './answerText';

describe('answerText utilities', () => {
  it('parses markdown formatting into structured blocks with word indices', () => {
    const text = '## What is Force?\n\nForce is a **push or pull** upon an object.';
    const blocks = parseAnswer(text);
    expect(blocks).toHaveLength(2);
    expect(blocks[0]?.kind).toBe('heading');
    expect(blocks[1]?.kind).toBe('paragraph');
  });

  it('extracts clean speech text and accurately maps character indices to word indices', () => {
    const text = '## What is Force?\n\nForce is a **push or pull** upon an object.';
    const { speechText, wordStarts, totalWords } = extractSpokenWords(text);

    expect(totalWords).toBe(12);
    expect(speechText).toBe('What is Force? Force is a push or pull upon an object.');
    expect(wordStarts).toHaveLength(12);

    // Verify word 0: "What" starts at 0
    expect(wordStarts[0]).toBe(0);
    expect(charIndexToWordIndex(0, wordStarts)).toBe(0);
    expect(charIndexToWordIndex(2, wordStarts)).toBe(0);

    // Verify word 1: "is" starts at 5
    expect(wordStarts[1]).toBe(5);
    expect(charIndexToWordIndex(5, wordStarts)).toBe(1);
    expect(charIndexToWordIndex(6, wordStarts)).toBe(1);

    // Verify word 2: "Force?" starts at 8
    expect(wordStarts[2]).toBe(8);
    expect(charIndexToWordIndex(8, wordStarts)).toBe(2);

    // Verify word 3: "Force" starts at 15
    expect(wordStarts[3]).toBe(15);
    expect(charIndexToWordIndex(15, wordStarts)).toBe(3);

    // Verify word 6: "push"
    expect(charIndexToWordIndex(wordStarts[6]!, wordStarts)).toBe(6);

    // Verify last word: "object."
    expect(charIndexToWordIndex(wordStarts[11]!, wordStarts)).toBe(11);
    expect(charIndexToWordIndex(speechText.length - 1, wordStarts)).toBe(11);
  });

  it('handles empty or blank texts gracefully', () => {
    const { speechText, wordStarts, totalWords } = extractSpokenWords('');
    expect(totalWords).toBe(0);
    expect(speechText).toBe('');
    expect(wordStarts).toHaveLength(0);
    expect(charIndexToWordIndex(0, wordStarts)).toBe(0);
  });
});
