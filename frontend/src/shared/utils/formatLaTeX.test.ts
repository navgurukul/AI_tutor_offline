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
    for (const input of [
      '$0.5$', '$12.50$', '$45°$',
      '$2ab$', '$2xy = 6$', '$2\\pi r$', '$10^{-7}$', '$100 \\Omega$', '$2(a+b)$',
      '$2\\lambda = 1$', '$60 rpm$', '$5 mA$', '$5 kHz$', '$2 rad/s$', '$2 mv$', '$3 xy$',
    ]) {
      expect(formatLaTeXDelimiters(input)).toBe(input);
    }
    expect(formatLaTeXDelimiters('$60 rpm$ and $E = mc^2$')).toBe('$60 rpm$ and $E = mc^2$');
  });

  it('preserves numeric equations whose last variable touches the closing dollar', () => {
    const formulas = [
      '$0 = mgh - \\frac{1}{2}mv^2$',
      '$180^\\circ = \\angle ABC + \\angle BCD + \\angle CAB$',
      '$0 = KE + PE$',
      '$100 = mgh$',
      '$0 = u + at$',
      '$1 + 2ab + a^2b^2$',
    ];
    for (const formula of formulas) {
      expect(formatLaTeXDelimiters(formula)).toBe(formula);
    }
  });

  it('preserves currency amounts in ordinary prose', () => {
    expect(formatLaTeXDelimiters('$5 and $10 more')).toBe('5 dollars and 10 dollars more');
    expect(formatLaTeXDelimiters('**$7.50** left')).toBe('**7 dollars and 50 cents** left');
    expect(formatLaTeXDelimiters('$1')).toBe('1 dollar');
    expect(formatLaTeXDelimiters('$5 + tax')).toBe('5 dollars + tax');
    expect(formatLaTeXDelimiters('$5 and $5 + tax')).toBe('5 dollars and 5 dollars + tax');
    expect(formatLaTeXDelimiters('$10')).toBe('10 dollars');
    expect(formatLaTeXDelimiters('$20, but $5 was refunded'))
      .toBe('20 dollars, but 5 dollars was refunded');
    expect(formatLaTeXDelimiters('It costs $5, and the formula is $E = mc^2$.'))
      .toBe('It costs 5 dollars, and the formula is $E = mc^2$.');
  });

  it('does not pair ordinary prices with later formulas', () => {
    expect(formatLaTeXDelimiters('The pen costs $12.50, so $x = 4$.'))
      .toBe('The pen costs 12 dollars and 50 cents, so $x = 4$.');
    expect(formatLaTeXDelimiters('discount 10%: $36. Then $d=4$.'))
      .toBe('discount 10%: 36 dollars. Then $d=4$.');
    expect(formatLaTeXDelimiters('$5+$10 = $15, and $y=mx+c$'))
      .toBe('5 dollars+10 dollars = 15 dollars, and $y=mx+c$');
  });

  it('does not pair a price with a later bracketed variable formula', () => {
    expect(formatLaTeXDelimiters('Original Price: $40\nNew Price ($N$)'))
      .toBe('Original Price: 40 dollars\nNew Price ($N$)');
    expect(formatLaTeXDelimiters('Original Price: $50\nNew Price ($N$)'))
      .toBe('Original Price: 50 dollars\nNew Price ($N$)');
  });

  it('formats price ranges without swallowing a following formula', () => {
    expect(formatLaTeXDelimiters('Range $5-$10; the formula is $v^2$.'))
      .toBe('Range 5 dollars-10 dollars; the formula is $v^2$.');
  });

  it.each(['×', '÷', '−'])('treats a trailing %s as an unfinished expression', (operator) => {
    const input = `Book Price: $40 New Price ${operator}$N$`;
    expect(formatLaTeXDelimiters(input)).toBe(`Book Price: 40 dollars New Price ${operator}$N$`);
  });

  it.each([':', ',', '–', '—', '<', '>', '"', "'", ';', '.', '?', '!']) (
    'does not pair a price with a later variable after %s',
    (punctuation) => {
      const input = `New Price $40 New Price${punctuation}$N$`;
      expect(formatLaTeXDelimiters(input)).toBe(
        `New Price 40 dollars New Price${punctuation}$N$`,
      );
    },
  );

  it.each(['.', ',', ':', ';', '!', '?'])('preserves formula operands before %s outside math', (punctuation) => {
    const input = `$x^2$${punctuation} The result is $y$`;
    expect(formatLaTeXDelimiters(input)).toBe(input);
  });

  it.each(['$n!$', '$5!$', '$2ab!$'])('preserves factorial formulas: %s', (formula) => {
    expect(formatLaTeXDelimiters(formula)).toBe(formula);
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
