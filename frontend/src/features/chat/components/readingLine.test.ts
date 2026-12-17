// @vitest-environment jsdom
import { cleanup, render } from '@testing-library/react';
import { createElement } from 'react';
import { afterEach, describe, expect, it } from 'vitest';
import MarkdownRenderer from '../../../shared/components/MarkdownRenderer';
import { phraseAround, readingLine, sentenceAround } from './readingLine';

afterEach(cleanup);

/** The bubble's phrase when the voice is on the first word that reads `word`, in an answer drawn as
 * the tutor draws it. */
function lineAt(markdown: string, word: string): string {
  const { container } = render(createElement(MarkdownRenderer, { content: markdown }));
  const words = Array.from(container.querySelectorAll<HTMLElement>('[data-word-index]'));
  const target = words.find((el) => el.textContent?.trim() === word);
  if (!target) throw new Error(`no word "${word}" in ${words.map((el) => el.textContent).join('|')}`);
  return readingLine(target);
}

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
    expect(lineAt('In some solids. Particles escape **as gas** before melting.', 'Particles'))
      .toBe('Particles escape as gas before melting.');
  });
});

describe('the sentence as an answer draws it', () => {
  it('shows a formula as a stand-in and keeps the sentence going past it', () => {
    const text = 'The energy is $E = mc^2$ for a body at rest. Then more.';
    expect(lineAt(text, 'energy')).toBe('The energy is (formula) for a body at rest.');
    expect(lineAt(text, 'rest.')).toBe('The energy is (formula) for a body at rest.');
  });

  it('never shows the source of a fraction', () => {
    expect(lineAt('Speed is $\\frac{d}{t}$ always.', 'Speed')).toBe('Speed is (formula) always.');
  });

  it('keeps a heading apart from the line under it', () => {
    const text = '## What is diffusion\nParticles spread out.';
    expect(lineAt(text, 'diffusion')).toBe('What is diffusion');
    expect(lineAt(text, 'Particles')).toBe('Particles spread out.');
  });

  it('keeps list items and paragraphs apart', () => {
    const text = 'Two kinds:\n- Solids keep shape\n- Liquids flow\n\nGases fill a jar.';
    expect(lineAt(text, 'Solids')).toBe('Solids keep shape');
    expect(lineAt(text, 'Liquids')).toBe('Liquids flow');
    expect(lineAt(text, 'Gases')).toBe('Gases fill a jar.');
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
