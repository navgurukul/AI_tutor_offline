const LATEX_SYMBOLS: Record<string, string> = {
  approx: '≈',
  times: '×',
  cdot: '·',
  div: '÷',
  pm: '±',
  leq: '≤',
  le: '≤',
  geq: '≥',
  ge: '≥',
  neq: '≠',
  ne: '≠',
  degree: '°',
  infty: '∞',
  Rightarrow: '⇒',
  rightarrow: '→',
  to: '→',
  mu: 'μ',
  theta: 'θ',
  pi: 'π',
  Delta: 'Δ',
  Omega: 'Ω',
  lambda: 'λ',
  Phi: 'Φ',
  Sigma: 'Σ',
  Gamma: 'Γ',
  alpha: 'α',
  beta: 'β',
  gamma: 'γ',
  delta: 'δ',
  sigma: 'σ',
  omega: 'ω',
  phi: 'φ',
  rho: 'ρ',
  eta: 'η',
  tau: 'τ',
  nu: 'ν',
  epsilon: 'ε',
  varepsilon: 'ε',
};

const SUPERSCRIPT_MAP: Record<string, string> = {
  '0': '⁰',
  '1': '¹',
  '2': '²',
  '3': '³',
  '4': '⁴',
  '5': '⁵',
  '6': '⁶',
  '7': '⁷',
  '8': '⁸',
  '9': '⁹',
  '+': '⁺',
  '-': '⁻',
  '=': '⁼',
  '(': '⁽',
  ')': '⁾',
  n: 'ⁿ',
  i: 'ⁱ',
};

const SUBSCRIPT_MAP: Record<string, string> = {
  '0': '₀',
  '1': '₁',
  '2': '₂',
  '3': '₃',
  '4': '₄',
  '5': '₅',
  '6': '₆',
  '7': '₇',
  '8': '₈',
  '9': '₉',
  '+': '₊',
  '-': '₋',
  '=': '₌',
  '(': '₍',
  ')': '₎',
  a: 'ₐ',
  e: 'ₑ',
  h: 'ₕ',
  i: 'ᵢ',
  j: 'ⱼ',
  k: 'ₖ',
  l: 'ₗ',
  m: 'ₘ',
  n: 'ₙ',
  o: 'ₒ',
  p: 'ₚ',
  r: 'ᵣ',
  s: 'ₛ',
  t: 'ₜ',
  u: 'ᵤ',
  v: 'ᵥ',
  x: 'ₓ',
};

const LATEX_MARKER_RE =
  /\\\\?[()[\]]|\\%|\\\{|\\\}|\\(?:text|mathrm|operatorname|vec|mathbf|frac|dfrac|tfrac|sqrt)\s*\{|\^\s*(?:\{\\circ\}|\\circ)|\\(?:left|right|sin|cos|tan|log|ln|approx|times|cdot|div|pm|leq?|geq?|neq?|degree|infty|Rightarrow|rightarrow|to|mu|theta|pi|Delta|Omega|lambda|Phi|Sigma|Gamma|alpha|beta|gamma|delta|sigma|omega|phi|rho|eta|tau|nu|epsilon|varepsilon)(?![A-Za-z])/;

const SIMPLE_TOKEN_RE = /^(?:[A-Za-z]|\d+(?:\.\d+)?)$/;
const DOLLAR_MATH_CMD_RE = /\\[A-Za-z]+|\\[%{}()[\]]/;
const FRAC_LEFT_BOUNDARY_RE = /[\p{L}\d⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉)]$/u;
const FRAC_RIGHT_BOUNDARY_RE = /^[\p{L}\d√]/u;
const ESCAPED_OPEN_BRACE = '\uE000';
const ESCAPED_CLOSE_BRACE = '\uE001';

/**
 * Returns true only when obvious LaTeX math delimiters or commands are present.
 * Avoids false triggers on plain prose, currency ("$5 and $10"), or normal parentheses.
 */
export function containsLatexMath(text: string): boolean {
  if (!text) return false;
  return LATEX_MARKER_RE.test(text);
}

function readBracedGroup(text: string, openBraceIndex: number): { content: string; end: number } | null {
  if (text[openBraceIndex] !== '{') return null;
  let depth = 0;
  for (let i = openBraceIndex; i < text.length; i += 1) {
    const ch = text[i];
    if (ch === '{') {
      depth += 1;
    } else if (ch === '}') {
      depth -= 1;
      if (depth === 0) {
        return { content: text.slice(openBraceIndex + 1, i), end: i + 1 };
      }
    }
  }
  return null;
}

function skipSpaces(text: string, index: number): number {
  let i = index;
  while (i < text.length && (text[i] === ' ' || text[i] === '\t')) i += 1;
  return i;
}

function toMappedScript(value: string, map: Record<string, string>, prefix: '^' | '_'): string {
  const mapped: string[] = [];
  for (const ch of value) {
    const glyph = map[ch];
    if (!glyph) return value.length === 1 ? `${prefix}${value}` : `${prefix}(${value})`;
    mapped.push(glyph);
  }
  return mapped.join('');
}

function stripDollarMathDelimiters(text: string): string {
  let out = '';
  let i = 0;

  while (i < text.length) {
    if (text[i] === '$' && text[i - 1] !== '\\' && text[i + 1] !== '$') {
      const newlineIndex = text.indexOf('\n', i + 1);
      const searchEnd = newlineIndex === -1 ? text.length : newlineIndex;
      let closeIndex = text.indexOf('$', i + 1);
      while (closeIndex !== -1 && closeIndex < searchEnd && text[closeIndex - 1] === '\\') {
        closeIndex = text.indexOf('$', closeIndex + 1);
      }
      if (closeIndex !== -1 && closeIndex < searchEnd) {
        const inner = text.slice(i + 1, closeIndex);
        const afterClose = text.slice(closeIndex + 1);
        if (
          inner &&
          !/^\s|\s$/.test(inner) &&
          !/^\d/.test(afterClose) &&
          DOLLAR_MATH_CMD_RE.test(inner)
        ) {
          out += inner;
          i = closeIndex + 1;
          continue;
        }
      }
    }

    out += text[i];
    i += 1;
  }

  return out;
}

function peekNextVisibleChar(input: string, index: number): string {
  const ch = input[index];
  if (!ch) return '';
  if (ch === '\\') {
    const unwrap = /^\\(?:text|mathrm|operatorname|vec|mathbf)(?![A-Za-z])/.exec(input.slice(index));
    if (unwrap) {
      const braceIdx = skipSpaces(input, index + unwrap[0].length);
      if (input[braceIdx] === '{') return input[braceIdx + 1] ?? '';
    }
    if (/^\\sqrt(?![A-Za-z])/.test(input.slice(index))) return '√';
  }
  return ch;
}

function convertStructured(input: string): string {
  let out = '';
  let i = 0;

  while (i < input.length) {
    if (input[i] === '\\') {
      // Unwrap \text{...}, \mathrm{...}, \operatorname{...}, \vec{...}, \mathbf{...} preserving inner whitespace.
      const textCmd = /^(?:\\(?:text|mathrm|operatorname|vec|mathbf))(?![A-Za-z])/.exec(input.slice(i));
      if (textCmd) {
        const braceIdx = skipSpaces(input, i + textCmd[0].length);
        const group = readBracedGroup(input, braceIdx);
        if (group) {
          out += convertStructured(group.content);
          i = group.end;
          continue;
        }
      }

      // Convert \frac{a}{b}, \dfrac{a}{b}, \tfrac{a}{b} -> bracket each side unless it is a single letter or plain number.
      const fracCmd = /^\\(?:frac|dfrac|tfrac)(?![A-Za-z])/.exec(input.slice(i));
      if (fracCmd) {
        const numIdx = skipSpaces(input, i + fracCmd[0].length);
        const numGroup = readBracedGroup(input, numIdx);
        if (numGroup) {
          const denIdx = skipSpaces(input, numGroup.end);
          const denGroup = readBracedGroup(input, denIdx);
          if (denGroup) {
            const num = convertInner(numGroup.content).trim();
            const den = convertInner(denGroup.content).trim();
            const formatPart = (part: string) => (SIMPLE_TOKEN_RE.test(part) ? part : `(${part})`);
            const before = FRAC_LEFT_BOUNDARY_RE.test(out) ? ' ' : '';
            const after = FRAC_RIGHT_BOUNDARY_RE.test(peekNextVisibleChar(input, denGroup.end)) ? ' ' : '';
            out += `${before}${formatPart(num)}/${formatPart(den)}${after}`;
            i = denGroup.end;
            continue;
          }
        }
      }

      // Convert \sqrt{x} -> √x for simple single tokens or √(x) otherwise.
      if (input.startsWith('\\sqrt', i) && !/[A-Za-z]/.test(input[i + 5] ?? '')) {
        const radIdx = skipSpaces(input, i + 5);
        const radGroup = readBracedGroup(input, radIdx);
        if (radGroup) {
          const rad = convertInner(radGroup.content).trim();
          out += rad.length === 1 ? `√${rad}` : `√(${rad})`;
          i = radGroup.end;
          continue;
        }
      }
    }

    out += input[i];
    i += 1;
  }

  return out;
}

function convertScripts(input: string): string {
  let out = '';
  let i = 0;

  while (i < input.length) {
    const ch = input[i];
    if ((ch === '^' || ch === '_') && i + 1 < input.length) {
      const map = ch === '^' ? SUPERSCRIPT_MAP : SUBSCRIPT_MAP;
      const next = input[i + 1]!;
      if (next === '{') {
        const group = readBracedGroup(input, i + 1);
        if (group) {
          out += toMappedScript(convertScripts(group.content), map, ch);
          i = group.end;
          continue;
        }
      } else {
        const glyph = map[next];
        if (glyph) {
          out += glyph;
          i += 2;
          continue;
        }
      }
    }

    out += ch;
    i += 1;
  }

  return out;
}

function convertInner(input: string): string {
  // 1. Strip display/inline delimiters (double-escaped first, then single-escaped) and
  //    protect escaped braces before brace-delimited commands are parsed.
  let s = input
    .replace(/(?:\\\\|\\)[()[\]]/g, '')
    .replace(/\\\{/g, ESCAPED_OPEN_BRACE)
    .replace(/\\\}/g, ESCAPED_CLOSE_BRACE)
    .replace(/\\%/g, '%')
    // 2. Remove \left and \right without touching commands like \leftarrow or \leftrightarrow.
    .replace(/\\(?:left|right)(?![A-Za-z])/g, '')
    // 3. Degree markers before general superscript handling.
    .replace(/\^\s*\{\\circ\}|\^\s*\\circ/g, '°');

  // 4. Named symbols and Greek letters before unwrapping \text{...} so e.g.
  //    \cdot\text{m} does not merge into \cdotm.
  s = s.replace(/\\([A-Za-z]+)(?![A-Za-z])/g, (match, name: string) => LATEX_SYMBOLS[name] ?? match);

  // 5. Common math functions (\sin, \cos, \tan, \log, \ln) with clean spacing.
  s = s.replace(
    /\\(sin|cos|tan|log|ln)(?![A-Za-z])/g,
    (_match, fn: string, offset: number, source: string) => {
      const prev = source[offset - 1] ?? '';
      const next = source[offset + fn.length + 1] ?? '';
      const before = /[A-Za-z0-9]/.test(prev) ? ' ' : '';
      const after = next && !/[\s()[\]{}.,;:!?_^]/.test(next) ? ' ' : '';
      return `${before}${fn}${after}`;
    },
  );

  // 6. Structured commands (\text, \mathrm, \operatorname, \vec, \mathbf, \frac, \dfrac, \tfrac, \sqrt).
  s = convertStructured(s);

  // 7. LaTeX spacing commands.
  s = s.replace(/\\(?:quad|qquad)/g, ' ').replace(/\\[,;:]/g, ' ').replace(/\\!/g, '');

  // 8. Superscripts and subscripts.
  s = convertScripts(s);

  return s;
}

/**
 * Converts common math/science LaTeX into clean, readable Unicode plain text.
 * Leaves ordinary plain text, currency, brackets, and non-LaTeX input unchanged.
 * Safe on malformed/unclosed delimiters; never throws or executes HTML.
 */
export function formatLatexToUnicode(text: string): string {
  if (!text || !containsLatexMath(text)) return text;
  return convertInner(stripDollarMathDelimiters(text))
    .replaceAll(ESCAPED_OPEN_BRACE, '{')
    .replaceAll(ESCAPED_CLOSE_BRACE, '}')
    .split('\n')
    .map((line) => line.replace(/[ \t]{2,}/g, ' '))
    .join('\n');
}
