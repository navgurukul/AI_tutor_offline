import { describe, expect, it } from 'vitest';
import { containsLatexMath, formatLatexToUnicode } from './formatLatexToUnicode';

describe('containsLatexMath', () => {
  it('detects common LaTeX delimiters and math commands', () => {
    expect(containsLatexMath('\\(20\\text{ N}\\)')).toBe(true);
    expect(containsLatexMath('\\[F = ma\\]')).toBe(true);
    expect(containsLatexMath('20\\text{ N}\\cdot\\text{m}^2/\\text{C}')).toBe(true);
    expect(containsLatexMath('\\mathrm{kg}')).toBe(true);
    expect(containsLatexMath('\\frac{1}{2}')).toBe(true);
    expect(containsLatexMath('\\sqrt{x+1}')).toBe(true);
    expect(containsLatexMath('\\approx 5')).toBe(true);
    expect(containsLatexMath('5 \\times 10')).toBe(true);
    expect(containsLatexMath('180^\\circ')).toBe(true);
    expect(containsLatexMath('180^{\\circ}')).toBe(true);
    expect(containsLatexMath('\\theta = 30\\degree')).toBe(true);
    expect(containsLatexMath('\\Delta \\Phi')).toBe(true);
  });

  it('does not trigger on plain text, currency, parentheses, or file paths', () => {
    for (const plain of [
      '',
      'Chlorophyll absorbs sunlight',
      '20 N m^2/C',
      '$5 and $10',
      'Price is $5-$10',
      '(about 20)',
      'It is total energy',
      'Minutes spent studying',
      'C:\\Users\\notes\\file.txt',
      '\\textbook notes',
      '<img src=x onerror=alert(1)>',
    ]) {
      expect(containsLatexMath(plain)).toBe(false);
    }
  });
});

describe('formatLatexToUnicode', () => {
  it('converts the exact pasted electric flux string cleanly', () => {
    const input =
      'The net electric flux through the closed surface is \\(5.65 \\times 10^5\\text{ N}\\cdot\\text{m}^2/\\text{C}\\) (or \\(\\text{V}\\cdot\\text{m}\\)).';
    expect(formatLatexToUnicode(input)).toBe(
      'The net electric flux through the closed surface is 5.65 × 10⁵ N·m²/C (or V·m).',
    );
  });

  it('converts the electric flux string with \\approx cleanly', () => {
    const input =
      'The net electric flux through the closed surface is \\(\\approx 5.65 \\times 10^5\\text{ N}\\cdot\\text{m}^2/\\text{C}\\) (or \\(\\text{V}\\cdot\\text{m}\\))';
    expect(formatLatexToUnicode(input)).toBe(
      'The net electric flux through the closed surface is ≈ 5.65 × 10⁵ N·m²/C (or V·m)',
    );
  });

  it('converts submitted square and surface flux examples cleanly', () => {
    expect(
      formatLatexToUnicode('The electric flux through the square is \\(20\\text{ N}\\cdot\\text{m}^2/\\text{C}\\).'),
    ).toBe('The electric flux through the square is 20 N·m²/C.');
    expect(
      formatLatexToUnicode('The electric flux through the surface is \\(20\\text{ N}\\cdot\\text{m}^2\\text{ C}^{-1}\\).'),
    ).toBe('The electric flux through the surface is 20 N·m² C⁻¹.');
  });

  it('converts symbols, Greek letters, degrees, fractions, roots, and scripts', () => {
    expect(formatLatexToUnicode('\\(\\frac{1}{2}\\)')).toBe('1/2');
    expect(formatLatexToUnicode('\\(\\frac{a + b}{c - d}\\)')).toBe('(a + b)/(c - d)');
    expect(formatLatexToUnicode('\\(\\sqrt{x+1}\\)')).toBe('√(x+1)');
    expect(formatLatexToUnicode('\\(\\sqrt{9} = 3\\)')).toBe('√9 = 3');
    expect(formatLatexToUnicode('\\(\\mu_0, \\theta, \\pi, \\Delta, \\Omega, \\lambda, \\Phi, \\Sigma, \\alpha, \\beta, \\epsilon, \\varepsilon\\)'))
      .toBe('μ₀, θ, π, Δ, Ω, λ, Φ, Σ, α, β, ε, ε');
    expect(formatLatexToUnicode('\\(10 \\div 2 \\pm 1, a \\leq b \\geq c \\neq d, 90^\\circ, 45^{\\circ}, 30\\degree, x \\to \\infty\\)'))
      .toBe('10 ÷ 2 ± 1, a ≤ b ≥ c ≠ d, 90°, 45°, 30°, x → ∞');
    expect(formatLatexToUnicode('\\(\\mathrm{H}_2\\mathrm{O}, x^{abc}, y_{12}\\)')).toBe('H₂O, x^(abc), y₁₂');
  });

  it('leaves plain text, currency, parentheses, and unclosed delimiters safe and readable', () => {
    expect(formatLatexToUnicode('Chlorophyll absorbs sunlight')).toBe('Chlorophyll absorbs sunlight');
    expect(formatLatexToUnicode('$5 and $10')).toBe('$5 and $10');
    expect(formatLatexToUnicode('(about 20)')).toBe('(about 20)');
    expect(formatLatexToUnicode('flux is \\(20')).toBe('flux is 20');
    expect(formatLatexToUnicode('C:\\Users\\notes\\file.txt')).toBe('C:\\Users\\notes\\file.txt');
    expect(formatLatexToUnicode('bad \\frac{1')).toBe('bad \\frac{1');
    expect(formatLatexToUnicode('<img src=x onerror=alert(1)>')).toBe('<img src=x onerror=alert(1)>');
  });
});
