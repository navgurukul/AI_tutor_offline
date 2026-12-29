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
    expect(containsLatexMath('\\dfrac{1}{2}')).toBe(true);
    expect(containsLatexMath('\\tfrac{a}{b}')).toBe(true);
    expect(containsLatexMath('\\vec{E}')).toBe(true);
    expect(containsLatexMath('\\mathbf{F}')).toBe(true);
    expect(containsLatexMath('\\sin x')).toBe(true);
    expect(containsLatexMath('\\cos\\theta')).toBe(true);
    expect(containsLatexMath('\\tan(x)')).toBe(true);
    expect(containsLatexMath('\\log x')).toBe(true);
    expect(containsLatexMath('\\ln(x)')).toBe(true);
    expect(containsLatexMath('\\left(x\\right)')).toBe(true);
    expect(containsLatexMath('\\rho, \\eta, \\tau, \\nu, \\Gamma, \\Rightarrow')).toBe(true);
    expect(containsLatexMath('10\\%')).toBe(true);
    expect(containsLatexMath('\\{a, b\\}')).toBe(true);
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
      '\\leftarrow',
      '\\leftrightarrow',
      '10%',
      '{a, b}',
      'sin(x)',
      'cos theta',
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

  it('brackets fraction sides unless they are a single letter or plain number', () => {
    expect(formatLatexToUnicode('\\(\\frac{1}{2x}\\)')).toBe('1/(2x)');
    expect(formatLatexToUnicode('\\(\\frac{V}{IR}\\)')).toBe('V/(IR)');
    expect(formatLatexToUnicode('\\(\\frac{ab}{cd}\\)')).toBe('(ab)/(cd)');
    expect(formatLatexToUnicode('\\(\\frac{1}{2}\\)')).toBe('1/2');
    expect(formatLatexToUnicode('\\(\\frac{a}{b}\\)')).toBe('a/b');
    expect(formatLatexToUnicode('\\(\\frac{2.5}{x}\\)')).toBe('2.5/x');
    expect(formatLatexToUnicode('\\(\\dfrac{1}{2x}\\)')).toBe('1/(2x)');
    expect(formatLatexToUnicode('\\(\\tfrac{V}{IR}\\)')).toBe('V/(IR)');
  });

  it('separates mixed numbers and adjacent tokens around fractions without unwanted spaces', () => {
    expect(formatLatexToUnicode('1\\frac{1}{2}\\text{ hours}')).toBe('1 1/2 hours');
    expect(formatLatexToUnicode('\\(1\\frac{1}{2}\\text{ hours}\\)')).toBe('1 1/2 hours');
    expect(formatLatexToUnicode('(\\(1\\frac{1}{2}\\text{ hours}\\))')).toBe('(1 1/2 hours)');
    expect(formatLatexToUnicode('1\\frac{1}{2}\\text{hours}')).toBe('1 1/2 hours');
    expect(formatLatexToUnicode('2\\frac{1}{2}')).toBe('2 1/2');
    expect(formatLatexToUnicode('10\\frac{3}{4}')).toBe('10 3/4');
    expect(formatLatexToUnicode('-3\\frac{1}{2}')).toBe('-3 1/2');
    expect(formatLatexToUnicode('1\\dfrac{1}{2}')).toBe('1 1/2');
    expect(formatLatexToUnicode('2\\tfrac{1}{2}')).toBe('2 1/2');
    expect(formatLatexToUnicode('1\\frac{1}{2x}')).toBe('1 1/(2x)');
    expect(formatLatexToUnicode('1 \\frac{1}{2}')).toBe('1 1/2');
    expect(formatLatexToUnicode('\\frac{11}{2}')).toBe('11/2');
    expect(formatLatexToUnicode('(\\frac{1}{2})')).toBe('(1/2)');
    expect(formatLatexToUnicode('+\\frac{1}{2}')).toBe('+1/2');
    expect(formatLatexToUnicode('-\\frac{1}{2}')).toBe('-1/2');
    expect(formatLatexToUnicode('=\\frac{1}{2}')).toBe('=1/2');
    expect(formatLatexToUnicode('x^{\\frac{1}{2}}')).toBe('x^(1/2)');
    expect(formatLatexToUnicode('\\frac{1}{2}\\frac{3}{4}')).toBe('1/2 3/4');
    expect(formatLatexToUnicode('\\frac{1\\frac{1}{2}}{3}')).toBe('(1 1/2)/3');
    expect(formatLatexToUnicode('$1\\frac{1}{2}$')).toBe('1 1/2');
    expect(formatLatexToUnicode('\\frac{1}{2}\\pi')).toBe('1/2 π');
    expect(formatLatexToUnicode('\\frac{1}{2}\\sqrt{3}')).toBe('1/2 √3');
    expect(formatLatexToUnicode('2\\sqrt{3}')).toBe('2√3');
    expect(formatLatexToUnicode('2\\sin\\theta')).toBe('2 sin θ');
    expect(formatLatexToUnicode('(\\cos\\theta)')).toBe('(cos θ)');
  });

  it('converts functions, vectors, bold, left/right, missing Greek letters, and \\Rightarrow', () => {
    expect(formatLatexToUnicode('\\(\\Phi = \\vec{E} \\cdot \\vec{A} = EA\\cos\\theta\\)')).toBe(
      'Φ = E · A = EA cos θ',
    );
    expect(formatLatexToUnicode('\\(\\sin(x), \\cos\\theta, \\tan 45^\\circ, \\log_{10} x, \\ln(e)\\)')).toBe(
      'sin(x), cos θ, tan 45°, log₁₀ x, ln(e)',
    );
    expect(formatLatexToUnicode('\\(\\mathbf{F} = \\left(a + b\\right)\\)')).toBe('F = (a + b)');
    expect(formatLatexToUnicode('\\(\\leftarrow \\text{ and } \\leftrightarrow\\)')).toBe(
      '\\leftarrow and \\leftrightarrow',
    );
    expect(formatLatexToUnicode('\\(\\rho, \\eta, \\tau, \\nu, \\Gamma, A \\Rightarrow B\\)')).toBe(
      'ρ, η, τ, ν, Γ, A ⇒ B',
    );
  });

  it('strips inline $...$ delimiters only when they contain a LaTeX command', () => {
    expect(formatLatexToUnicode('$F = 5 \\times 10$')).toBe('F = 5 × 10');
    expect(formatLatexToUnicode('$5 and $10')).toBe('$5 and $10');
    expect(formatLatexToUnicode('Cost is $5 and $10')).toBe('Cost is $5 and $10');
    expect(formatLatexToUnicode('pay $5 then $F = 5 \\times 10$')).toBe('pay $5 then F = 5 × 10');
    expect(formatLatexToUnicode('$a$ and $10\\%$')).toBe('$a$ and 10%');
  });

  it('unescapes \\%, \\{, and \\} without breaking brace-delimited commands', () => {
    expect(formatLatexToUnicode('10\\%')).toBe('10%');
    expect(formatLatexToUnicode('\\{a, b\\}')).toBe('{a, b}');
    expect(formatLatexToUnicode('\\text{set \\{a, b\\} at 10\\%}')).toBe('set {a, b} at 10%');
    expect(formatLatexToUnicode('\\vec{\\{E\\}}')).toBe('{E}');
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
