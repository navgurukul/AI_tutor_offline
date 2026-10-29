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
  return text
    // Replace \[ and \\[ with $$
    .replace(/(?:\\\\|\\)\[/g, () => '$$')
    // Replace \] and \\] with $$
    .replace(/(?:\\\\|\\)\]/g, () => '$$')
    // Replace \( and \\( with $
    .replace(/(?:\\\\|\\)\(/g, () => '$')
    // Replace \) and \\) with $
    .replace(/(?:\\\\|\\)\)/g, () => '$');
}
