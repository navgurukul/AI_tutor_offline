import { describe, expect, it } from 'vitest';
import { formatLaTeXDelimiters } from './formatLaTeX';

describe('formatLaTeXDelimiters', () => {
  it('replaces \\( with $ and \\) with $', () => {
    const raw = 'A body has a charge of \\(-3.2\\times10^{-18}\\,C\\). Find the count.';
    const formatted = formatLaTeXDelimiters(raw);
    expect(formatted).toBe('A body has a charge of $-3.2\\times10^{-18}\\,C$. Find the count.');
  });

  it('replaces \\[ with $$ and \\] with $$', () => {
    const raw = 'The force is given by:\n\\[F = \\frac{k|q_1 q_2|}{r^2}\\]';
    const formatted = formatLaTeXDelimiters(raw);
    expect(formatted).toBe('The force is given by:\n$$F = \\frac{k|q_1 q_2|}{r^2}$$');
  });

  it('handles double-escaped delimiters \\\\( ... \\\\) and \\\\[ ... \\\\]', () => {
    const raw = 'Double: \\\\(x = 5\\\\) and \\\\[y = 10\\\\]';
    const formatted = formatLaTeXDelimiters(raw);
    expect(formatted).toBe('Double: $x = 5$ and $$y = 10$$');
  });

  it('leaves standard dollar delimiters intact', () => {
    const raw = 'Dividing $-3.2 \\times 10^{-18}$ by $-1.6 \\times 10^{-19}$ gives 20.';
    const formatted = formatLaTeXDelimiters(raw);
    expect(formatted).toBe(raw);
  });

  it('handles empty or blank string gracefully', () => {
    expect(formatLaTeXDelimiters('')).toBe('');
  });
});
