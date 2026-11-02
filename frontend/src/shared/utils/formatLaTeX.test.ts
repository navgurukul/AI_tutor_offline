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

  it('handles empty string safely', () => {
    expect(formatLaTeXDelimiters('')).toBe('');
  });

  it('handles escaped backslashes correctly', () => {
    const input = '\\\\[ x \\\\] and \\\\( y \\\\)';
    const output = formatLaTeXDelimiters(input);
    expect(output).toBe('$$ x $$ and $ y $');
  });
});
