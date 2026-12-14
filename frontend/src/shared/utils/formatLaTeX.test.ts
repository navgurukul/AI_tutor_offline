import { describe, expect, it } from 'vitest';
import { formatLaTeXDelimiters } from './formatLaTeX';

describe('formatLaTeXDelimiters', () => {
  it('converts bracketed display math to double dollars', () => {
    const input = '\\[\nF = \\frac{k|q_1 q_2|}{r^2}\n\\]';
    const output = formatLaTeXDelimiters(input);
    expect(output).toBe('$$\nF = \\frac{k|q_1 q_2|}{r^2}\n$$');
  });

  it('converts parenthesized inline math to single dollars', () => {
    const input = 'Charge is \\(-3.2\\times10^{-18}\\) C.';
    const output = formatLaTeXDelimiters(input);
    expect(output).toBe('Charge is $-3.2\\times10^{-18}$ C.');
  });

  it('preserves existing dollar-delimited math', () => {
    const input = 'Formula $F = ma$ and $$E = mc^2$$.';
    const output = formatLaTeXDelimiters(input);
    expect(output).toBe('Formula $F = ma$ and $$E = mc^2$$.');
  });

  it('preserves numeric-first formulas rather than formatting them as currency', () => {
    for (const input of ['$2ab$', '$2xy = 6$', '$2\\pi r$', '$10^{-7}$', '$100 \\Omega$', '$2(a+b)$', '$45°$', '$2\\lambda = 1$']) {
      expect(formatLaTeXDelimiters(input)).toBe(input);
    }
  });

  it('preserves currency amounts in ordinary prose', () => {
    expect(formatLaTeXDelimiters('$5 and $10 more')).toBe('5 dollars and 10 dollars more');
    expect(formatLaTeXDelimiters('**$7.50** left')).toBe('**7 dollars and 50 cents** left');
    expect(formatLaTeXDelimiters('$1')).toBe('1 dollar');
    expect(formatLaTeXDelimiters('$5 + tax')).toBe('5 dollars + tax');
  });

  it('converts currency amounts while keeping the following math expression intact', () => {
    expect(formatLaTeXDelimiters('The price is $12.50 and $5; the formula is $2\\pi r$.'))
      .toBe('The price is 12 dollars and 50 cents and 5 dollars; the formula is $2\\pi r$.');
  });

  it('keeps currency amounts before another inline formula from swallowing that formula', () => {
    expect(formatLaTeXDelimiters('You have **$7.50** left. The equation is $2\\pi r$.'))
      .toBe('You have **7 dollars and 50 cents** left. The equation is $2\\pi r$.');
  });

  it('formats a ring as degrees only in a clear Greek-angle equation', () => {
    expect(formatLaTeXDelimiters('$α+β+γ=180∘$')).toBe('$α+β+γ=180°$');
    expect(formatLaTeXDelimiters('\\(α+β+γ=180∘\\)')).toBe('$α+β+γ=180°$');
    expect(formatLaTeXDelimiters('`α+β+γ=180∘`')).toBe('`α+β+γ=180°`');
  });

  it('formats repeated numeric ring markers as degrees in an angle calculation', () => {
    expect(formatLaTeXDelimiters('$180∘−50∘−60∘=70∘$')).toBe('$180°−50°−60°=70°$');
  });

  it('preserves ring and composition operators outside degree contexts', () => {
    expect(formatLaTeXDelimiters('$f∘g$ and $f\\circ g$')).toBe('$f∘g$ and $f\\circ g$');
    expect(formatLaTeXDelimiters('$2∘3 = x$')).toBe('$2∘3 = x$');
    expect(formatLaTeXDelimiters('180° and $180^\\circ$, $180^{\\circ}$, $180\\degree$'))
      .toBe('180° and $180^\\circ$, $180^{\\circ}$, $180\\degree$');
  });

  it('handles empty string safely', () => {
    expect(formatLaTeXDelimiters('')).toBe('');
  });

  it('handles escaped backslashes correctly', () => {
    const input = '\\\\[ x \\\\] and \\\\( y \\\\)';
    const output = formatLaTeXDelimiters(input);
    expect(output).toBe('$$ x $$ and $ y $');
  });
});
