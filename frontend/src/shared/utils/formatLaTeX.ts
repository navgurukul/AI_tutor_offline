/**
 * Pre-processes tutor answers for display, including standard Markdown math syntax:
 * - Replaces all instances of \( with $ (inline math)
 * - Replaces all instances of \) with $ (inline math)
 * - Replaces all instances of \[ with $$ (block math)
 * - Replaces all instances of \] with $$ (block math)
 *
 * Uses a replacer function so that JavaScript's replace() does not treat '$$' as an escape
 * sequence for a single '$'.
 */
export function formatLaTeXDelimiters(text: string): string {
  if (!text) return '';
  const formatted = text
    // Replace \[ and \\[ with $$
    .replace(/(?:\\\\|\\)\[/g, () => '$$')
    // Replace \] and \\] with $$
    .replace(/(?:\\\\|\\)\]/g, () => '$$')
    // Replace \( and \\( with $
    .replace(/(?:\\\\|\\)\(/g, () => '$')
    // Replace \) and \\) with $
    .replace(/(?:\\\\|\\)\)/g, () => '$');
  return formatBareVariableScripts(
    normalizeContextualRingDegrees(formatDollarAmounts(formatted)),
  );
}

const FORMULA_CLOSING_CONTENT = new RegExp(
  String.raw`[^\s[({=+\-*\/^−×÷–—<>≤≥:"',.;!?]$`,
);

/** Converts currency amounts in prose before Markdown's dollar-math parser sees them. */
function formatDollarAmounts(text: string): string {
  const amountPattern = /\$(\d+(?:,\d{3})*(?:\.\d+)?)/g;
  return text.replace(amountPattern, (match, amount: string, offset: number, source: string) => {
    const afterAmount = source.slice(offset + match.length);
    if (afterAmount.startsWith('$')) return match;

    const beforeAmount = source.slice(0, offset);
    if (/\$\d+(?:,\d{3})*(?:\.\d+)?-$/.test(beforeAmount)) {
      return currencyWords(amount);
    }

    const nextDollar = afterAmount.indexOf('$');
    if (nextDollar >= 0) {
      const afterNextDollar = afterAmount.slice(nextDollar + 1);
      // A new numeric amount starts a currency item, rather than closing math.
      if (/^\d/.test(afterNextDollar)) return currencyWords(amount);

      const between = `${amount}${afterAmount.slice(0, nextDollar)}`.replace(/\*\*|__|`/g, '');
      const closesFormula = FORMULA_CLOSING_CONTENT.test(between);
      if (closesFormula || !containsOrdinaryMathProse(between)) return match;
    }

    return currencyWords(amount);
  });
}

function containsOrdinaryMathProse(expression: string): boolean {
  const prose = expression
    .replace(/\\(?:text|mathrm|operatorname)\s*\{[^{}]*\}/g, ' ')
    .replace(/\\[A-Za-z]+/g, ' ')
    .replace(/\\[^\sA-Za-z]/g, ' ')
    .replace(
      /\b(?:kg|mg|g|km|cm|mm|m|ms|s|min|h|ml|l|n|kn|j|kj|w|kw|pa|kpa|mpa|v|a|hz|mol|k|c|f|ev|t|wb|ohm|ohms|newtons?|meters?|metres?|seconds?|grams?|joules?|watts?|volts?|amperes?|kilograms?|milligrams?|kelvins?)\b/giu,
      ' ',
    );
  return (prose.match(/\b[A-Za-z]{2,}\b/g) ?? []).length >= 2;
}

function currencyWords(amount: string): string {
  const [whole, fractional] = amount.split('.');
  const dollars = whole ?? amount;
  const dollarUnit = Number(dollars.replace(/,/g, '')) === 1 ? 'dollar' : 'dollars';
  if (fractional === undefined) return `${dollars} ${dollarUnit}`;
  if (fractional.length > 2) return `${amount} dollars`;

  const cents = Number(fractional.padEnd(2, '0'));
  if (cents === 0) return `${dollars} ${dollarUnit}`;
  const centUnit = cents === 1 ? 'cent' : 'cents';
  return `${dollars} ${dollarUnit} and ${cents} ${centUnit}`;
}

function normalizeContextualRingDegrees(text: string): string {
  const parts = text.split(/([.!?;]\s+|\n+)/);
  for (let index = 0; index < parts.length; index += 2) {
    const clause = parts[index] ?? '';
    const ringAngles = clause.match(/\d+(?:,\d{3})*(?:\.\d+)?∘(?![\p{L}\p{N}_])/gu) ?? [];
    const greekEquation = /(?:[αβγθΑΒΓΘ]|\\(?:alpha|beta|gamma|theta))[^=]*=/.test(clause);
    const repeatedAngleEquation = ringAngles.length > 1 && /[=+\-−]/.test(clause);
    if (!ringAngles.length || !(greekEquation && clause.includes('=') || repeatedAngleEquation)) {
      continue;
    }
    parts[index] = clause.replace(/(\d+(?:,\d{3})*(?:\.\d+)?)∘(?![\p{L}\p{N}_])/gu, '$1°');
  }
  return parts.join('');
}

function formatBareVariableScripts(text: string): string {
  const mathRanges: Array<[number, number]> = [];
  const mathPattern = /\$\$[\s\S]*?\$\$|\$[^$\n]*?\$/g;
  for (const match of text.matchAll(mathPattern)) {
    mathRanges.push([match.index ?? 0, (match.index ?? 0) + match[0].length]);
  }
  return text.replace(
    /(?<![\w\\])([A-Za-z])_((?:\{[A-Za-z0-9]+\}|[A-Za-z0-9]))(?![\w])/g,
    (match, variable: string, script: string, offset: number) => {
      if (mathRanges.some(([start, end]) => offset > start && offset < end)) return match;
      const cleanScript = script.replace(/[{}]/g, '');
      return `$${variable}_${cleanScript}$`;
    },
  );
}
