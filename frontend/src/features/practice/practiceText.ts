// The practice question an answer ends with, split off so the app can show it as "Your turn".
// The same rule as the backend's (tutor/practice.py practice_question): the last paragraph,
// starting "Practice question:", holding a question mark.

const PRACTICE = /(?:^|\n)[ \t>*_#-]*(?:quick\s+)?practice\s+question\s*[:*_]*\s*:?[ \t*_]*/gi;
// An answer a small model gives away after its question: "(Short answer: at rest)". Cut off,
// so the student never sees it.
const GIVEN_AWAY = /\s*[([]?\s*(?:short\s+|correct\s+|expected\s+)?answers?\s*[:=-].*$/i;

export interface SplitAnswer {
  body: string; // the answer without its practice question
  question: string | null;
}

export function splitPractice(text: string): SplitAnswer {
  const found = [...text.matchAll(PRACTICE)];
  const last = found.at(-1);
  if (!last || last.index === undefined) return { body: text, question: null };
  const rest = text.slice(last.index + last[0].length).trim();
  const question = rest.replace(/\*/g, '').split(/\s+/).join(' ').replace(GIVEN_AWAY, '').trim();
  if (!question || rest.includes('\n\n') || question.length > 400 || !question.includes('?')) {
    return { body: text, question: null };
  }
  return { body: text.slice(0, last.index).trimEnd(), question };
}
