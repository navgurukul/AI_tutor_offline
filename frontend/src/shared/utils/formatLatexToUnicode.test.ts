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
    expect(containsLatexMath('\\hat{i}')).toBe(true);
    expect(containsLatexMath('\\Theta')).toBe(true);
    expect(containsLatexMath('\\implies')).toBe(true);
    expect(containsLatexMath('\\propto')).toBe(true);
    expect(containsLatexMath('\\angle')).toBe(true);
    expect(containsLatexMath('\\leftarrow')).toBe(true);
    expect(containsLatexMath('\\Leftrightarrow')).toBe(true);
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
    expect(formatLatexToUnicode('\\frac{1}{2}\\frac{3}{4}')).toBe('(1/2)(3/4)');
    expect(formatLatexToUnicode('\\frac{1}{2}\\frac{1}{2}')).toBe('(1/2)(1/2)');
    expect(formatLatexToUnicode('\\frac{1}{2}\\frac{1}{3}\\frac{1}{4}')).toBe('(1/2)(1/3)(1/4)');
    expect(formatLatexToUnicode('\\dfrac{1}{2}\\tfrac{3}{4}')).toBe('(1/2)(3/4)');
    expect(formatLatexToUnicode('\\frac{1}{2}10')).toBe('(1/2)10');
    expect(formatLatexToUnicode('\\frac{3}{4}8')).toBe('(3/4)8');
    expect(formatLatexToUnicode('\\frac{1}{2}2.5')).toBe('(1/2)2.5');
    expect(formatLatexToUnicode('\\frac{1}{2}0.5')).toBe('(1/2)0.5');
    expect(formatLatexToUnicode('2\\frac{1}{2}\\frac{1}{3}')).toBe('2 (1/2)(1/3)');
    expect(formatLatexToUnicode('\\frac{ab}{cd}\\frac{1}{2}')).toBe('((ab)/(cd))(1/2)');
    expect(formatLatexToUnicode('\\frac{1}{2}\\cdot\\frac{1}{2}')).toBe('1/2·1/2');
    expect(formatLatexToUnicode('\\frac{1}{2} \\cdot \\frac{1}{2}')).toBe('1/2 · 1/2');
    expect(formatLatexToUnicode('\\frac{1}{2}\\times 10')).toBe('1/2× 10');
    expect(formatLatexToUnicode('It takes \\(1\\frac{1}{2}\\text{ hours}\\)')).toBe('It takes 1 1/2 hours');
    expect(formatLatexToUnicode('\\frac{1}{2}mv^2')).toBe('1/2 mv²');
    expect(formatLatexToUnicode('x\\frac{1}{2}')).toBe('x 1/2');
    expect(formatLatexToUnicode('x^{2}\\frac{1}{2}')).toBe('x² 1/2');
    expect(formatLatexToUnicode('x^2\\frac{1}{2}')).toBe('x² 1/2');
    expect(formatLatexToUnicode('a_{1}\\frac{1}{2}')).toBe('a₁ 1/2');
    expect(formatLatexToUnicode('10^{3}\\frac{1}{4}')).toBe('10³ 1/4');
    expect(formatLatexToUnicode('\\vec{F}\\frac{1}{2}')).toBe('F 1/2');
    expect(formatLatexToUnicode('\\mathbf{p}\\frac{1}{2}')).toBe('p 1/2');
    expect(formatLatexToUnicode('\\text{m}\\frac{1}{2}')).toBe('m 1/2');
    expect(formatLatexToUnicode('\\text{is }\\frac{1}{2}')).toBe('is 1/2');
    expect(formatLatexToUnicode('\\left(x\\right)\\frac{1}{2}')).toBe('(x) 1/2');
    expect(formatLatexToUnicode('\\frac{\\lambda}{2}')).toBe('λ/2');
    expect(formatLatexToUnicode('\\frac{\\Theta}{2}')).toBe('Θ/2');
    expect(formatLatexToUnicode('\\frac{1}{\\omega}')).toBe('1/ω');
    expect(formatLatexToUnicode('\\frac{\\alpha}{\\beta}')).toBe('α/β');
    expect(formatLatexToUnicode('\\frac{2\\lambda}{3}')).toBe('(2λ)/3');
    expect(formatLatexToUnicode('\\frac{\\alpha\\beta}{2}')).toBe('(αβ)/2');
    expect(formatLatexToUnicode('\\frac{2\\pi}{\\omega}')).toBe('(2π)/ω');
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
      '← and \\leftrightarrow',
    );
    expect(formatLatexToUnicode('\\(\\rho, \\eta, \\tau, \\nu, \\Gamma, A \\Rightarrow B\\)')).toBe(
      'ρ, η, τ, ν, Γ, A ⇒ B',
    );
    expect(formatLatexToUnicode('\\(F \\propto \\frac{1}{r^2}, \\angle ABC = 90^\\circ, x = 2 \\implies x^2 = 4, A \\Leftrightarrow B, \\left(A \\leftarrow B\\right)\\)')).toBe(
      'F ∝ 1/(r²), ∠ ABC = 90°, x = 2 ⇒ x² = 4, A ⇔ B, (A ← B)',
    );
  });

  it('converts unit vector \\hat{} using precomposed glyphs with combining fallback', () => {
    expect(formatLatexToUnicode('\\hat{i} + \\hat{j}')).toBe('î + ĵ');
    expect(formatLatexToUnicode('\\hat{k}')).toBe('k\u0302');
    expect(formatLatexToUnicode('\\vec{r} = 3\\hat{i} + 4\\hat{j} - 2\\hat{k}')).toBe('r = 3î + 4ĵ - 2k\u0302');
    expect(formatLatexToUnicode('\\hat{n}, \\hat{r}, \\hat{x}, \\hat{A}')).toBe('n\u0302, r\u0302, x\u0302, Â');
    expect(formatLatexToUnicode('\\(\\hat{i} \\cdot \\hat{i} = 1\\)')).toBe('î · î = 1');
    expect(formatLatexToUnicode('\\hat{AB}')).toBe('AB');
  });

  it('converts the complete Greek alphabet including variants and capitals', () => {
    expect(
      formatLatexToUnicode(
        '\\alpha\\beta\\gamma\\delta\\epsilon\\varepsilon\\zeta\\eta\\theta\\vartheta\\iota\\kappa\\varkappa\\lambda\\mu\\nu\\xi\\omicron\\pi\\varpi\\rho\\varrho\\sigma\\varsigma\\tau\\upsilon\\phi\\varphi\\chi\\psi\\omega',
      ),
    ).toBe('αβγδεεζηθϑικϰλμνξοπϖρϱσςτυφφχψω');
    expect(
      formatLatexToUnicode(
        '\\Alpha\\Beta\\Gamma\\Delta\\Epsilon\\Zeta\\Eta\\Theta\\Iota\\Kappa\\Lambda\\Mu\\Nu\\Xi\\Omicron\\Pi\\Rho\\Sigma\\Tau\\Upsilon\\Phi\\Chi\\Psi\\Omega',
      ),
    ).toBe('ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ');
    expect(formatLatexToUnicode('\\(\\Theta, \\Lambda, \\Pi, \\psi, \\kappa, \\varphi, \\xi, \\zeta, \\chi\\)')).toBe(
      'Θ, Λ, Π, ψ, κ, φ, ξ, ζ, χ',
    );
    expect(formatLatexToUnicode('\\(\\omega = 2\\pi f, \\rho = \\frac{m}{V}, \\Psi = \\varphi\\)')).toBe(
      'ω = 2π f, ρ = m/V, Ψ = φ',
    );
  });

  it('unescapes \\$ safely alongside other math in the same paste', () => {
    expect(formatLatexToUnicode('Cost \\$5 and \\(x^2\\)')).toBe('Cost $5 and x²');
    expect(formatLatexToUnicode('Cost \\$5 and \\$10 with \\(x^2\\)')).toBe('Cost $5 and $10 with x²');
    expect(formatLatexToUnicode('Cost \\$5 and $F = 5 \\times 10$')).toBe('Cost $5 and F = 5 × 10');
    expect(formatLatexToUnicode('Cost $5 and $10.')).toBe('Cost $5 and $10.');
    expect(formatLatexToUnicode('Cost $5, and $F = 5 \\times 10$')).toBe('Cost $5, and F = 5 × 10');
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
