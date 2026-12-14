/**
 * Pre-processes raw message strings containing LaTeX delimiters into standard Markdown math syntax:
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
  return formatBareVariableScripts(normalizeContextualRingDegrees(formatted));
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
