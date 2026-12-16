// What the bubble by the mascot shows when the student has scrolled away from the words being read:
// a short phrase of the sentence around the word, which moves on as the voice does. Taken from the
// page, so it reads as the answer shows it (no markdown, formulas as drawn).

const BLOCK = 'p, li, h1, h2, h3, h4, h5, h6, blockquote, td, th';
// About what fits on the bubble's one line.
const PHRASE_CHARS = 38;

export function readingLine(word: HTMLElement): string {
  const block = word.closest<HTMLElement>(BLOCK) ?? word.parentElement ?? word;
  const text = block.textContent ?? '';
  const before = document.createRange();
  before.selectNodeContents(block);
  before.setEndBefore(word);
  return phraseAround(text, before.toString().length);
}

/** Where the sentence of `text` that holds the character at `at` starts and ends. */
function sentenceBounds(text: string, at: number): [number, number] {
  const ends = /[.!?](?=\s|$)/g;
  let start = 0;
  let end = text.length;
  for (let match = ends.exec(text); match; match = ends.exec(text)) {
    if (match.index < at) start = match.index + 1;
    else {
      end = match.index + 1;
      break;
    }
  }
  return [start, end];
}

/** The sentence of `text` that holds the character at `at`. */
export function sentenceAround(text: string, at: number): string {
  const [start, end] = sentenceBounds(text, at);
  return text.slice(start, end).replace(/\s+/g, ' ').trim();
}

/** The phrase of that sentence holding the character at `at`, its words grouped to fit one line,
 * with "…" where the sentence goes on before or after it. */
export function phraseAround(text: string, at: number, size = PHRASE_CHARS): string {
  const [start, end] = sentenceBounds(text, at);
  const words = Array.from(text.slice(start, end).matchAll(/\S+/g), (m) => ({ word: m[0], at: start + m.index }));
  if (words.length === 0) return '';
  type Word = (typeof words)[number];
  const phrases: Word[][] = [];
  let current: Word[] = [];
  words.forEach((word, i) => {
    const length = current.reduce((sum, w) => sum + w.word.length + 1, 0) + word.word.length;
    // The sentence's last word stays with the phrase before it when it only just overflows, rather
    // than showing alone.
    const fits = length <= size || (i === words.length - 1 && length <= size + 10);
    if (current.length > 0 && !fits) {
      phrases.push(current);
      current = [];
    }
    current.push(word);
  });
  phrases.push(current);
  const index = Math.max(0, phrases.findLastIndex((p) => (p[0]?.at ?? Infinity) <= at));
  const phrase = (phrases[index] ?? []).map((w) => w.word).join(' ');
  return `${index > 0 ? '…' : ''}${phrase}${index < phrases.length - 1 ? '…' : ''}`;
}
