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
  alpha: 'α',
  beta: 'β',
  gamma: 'γ',
  delta: 'δ',
  sigma: 'σ',
  omega: 'ω',
  phi: 'φ',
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
  /\\\\?[()[\]]|\\(?:text|mathrm|operatorname|frac|sqrt)\s*\{|\^\s*(?:\{\\circ\}|\\circ)|\\(?:approx|times|cdot|div|pm|leq?|geq?|neq?|degree|infty|rightarrow|to|mu|theta|pi|Delta|Omega|lambda|Phi|Sigma|alpha|beta|gamma|delta|sigma|omega|phi|epsilon|varepsilon)(?![A-Za-z])/;

const SIMPLE_TOKEN_RE = /^[A-Za-z0-9μθπΔΩλΦΣαβγδσωφε]+$/;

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

function convertStructured(input: string): string {
  let out = '';
  let i = 0;

  while (i < input.length) {
    if (input[i] === '\\') {
      // Unwrap \text{...}, \mathrm{...}, \operatorname{...} preserving inner whitespace.
      const textCmd = /^(?:\\(?:text|mathrm|operatorname))/.exec(input.slice(i));
      if (textCmd) {
        const braceIdx = skipSpaces(input, i + textCmd[0].length);
        const group = readBracedGroup(input, braceIdx);
        if (group) {
          out += convertStructured(group.content);
          i = group.end;
          continue;
        }
      }

      // Convert \frac{a}{b} -> a/b for simple tokens or (a)/(b) otherwise.
      if (input.startsWith('\\frac', i) && !/[A-Za-z]/.test(input[i + 5] ?? '')) {
        const numIdx = skipSpaces(input, i + 5);
        const numGroup = readBracedGroup(input, numIdx);
        if (numGroup) {
          const denIdx = skipSpaces(input, numGroup.end);
          const denGroup = readBracedGroup(input, denIdx);
          if (denGroup) {
            const num = convertInner(numGroup.content).trim();
            const den = convertInner(denGroup.content).trim();
            if (SIMPLE_TOKEN_RE.test(num) && SIMPLE_TOKEN_RE.test(den)) {
              out += `${num}/${den}`;
            } else {
              out += `(${num})/(${den})`;
            }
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
  // 1. Strip display/inline delimiters (double-escaped first, then single-escaped).
  let s = input
    .replace(/(?:\\\\|\\)[()[\]]/g, '')
    // 2. Degree markers before general superscript handling.
    .replace(/\^\s*\{\\circ\}|\^\s*\\circ/g, '°');

  // 3. Named symbols and Greek letters before unwrapping \text{...} so e.g.
  //    \cdot\text{m} does not merge into \cdotm.
  s = s.replace(/\\([A-Za-z]+)(?![A-Za-z])/g, (match, name: string) => LATEX_SYMBOLS[name] ?? match);

  // 4. Structured commands (\text, \mathrm, \operatorname, \frac, \sqrt).
  s = convertStructured(s);

  // 5. LaTeX spacing commands.
  s = s.replace(/\\(?:quad|qquad)/g, ' ').replace(/\\[,;:]/g, ' ').replace(/\\!/g, '');

  // 6. Superscripts and subscripts.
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
  return convertInner(text)
    .split('\n')
    .map((line) => line.replace(/[ \t]{2,}/g, ' '))
    .join('\n');
}
