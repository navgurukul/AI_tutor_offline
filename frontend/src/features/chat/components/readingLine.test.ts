// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { phraseAround, readingLine, sentenceAround } from './readingLine';

describe('the sentence being read', () => {
  const text = 'Sublimation is a solid turning into gas. Camphor does it. So does dry ice!';

  it('is the one holding the word', () => {
    expect(sentenceAround(text, 0)).toBe('Sublimation is a solid turning into gas.');
    expect(sentenceAround(text, text.indexOf('Camphor'))).toBe('Camphor does it.');
    expect(sentenceAround(text, text.indexOf('dry'))).toBe('So does dry ice!');
  });

  it('keeps decimals inside a sentence', () => {
    expect(sentenceAround('It weighs 2.5 kg here. Done.', 3)).toBe('It weighs 2.5 kg here.');
  });

  it('is found on the page from the highlighted word', () => {
    document.body.innerHTML = `<ol><li><span data-word-index="0">In</span> some solids. <span data-word-index="3">Particles</span> escape <b>as gas</b> before melting.</li></ol>`;
    const word = document.querySelector<HTMLElement>('[data-word-index="3"]')!;
    expect(readingLine(word)).toBe('Particles escape as gas before melting.');
  });
});

describe('the phrase on the bubble', () => {
  const long = 'Intro. So the cold you feel is really heat leaving your skin for the colder air around it. Done.';
  const at = (word: string) => long.indexOf(word);

  it('is the part of a long sentence around the word, moving on as the voice does', () => {
    expect(phraseAround(long, at('So'), 38)).toBe('So the cold you feel is really heat…');
    expect(phraseAround(long, at('really'), 38)).toBe('So the cold you feel is really heat…');
    expect(phraseAround(long, at('leaving'), 38)).toBe('…leaving your skin for the colder air…');
    expect(phraseAround(long, at('around'), 38)).toBe('…around it.');
  });

  it('is the whole sentence when it fits', () => {
    expect(phraseAround(long, at('Done'), 38)).toBe('Done.');
  });
});
