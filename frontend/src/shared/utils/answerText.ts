// Answer text is plain text with a few marks: blank lines between blocks,
// "## " for a heading, "### " for a sub-heading, "- " for a list item and
// **two stars** around a key term. The screen and the voice both read it
// through here, so they agree on which word is which.
import { formatLaTeXDelimiters } from './formatLaTeX';

export type Piece = {
  text: string
  // Written between two stars.
  term: boolean
  // The word this is part of, counting from 0 through the whole answer.
  // Left out for the space between two words.
  word?: number
}

export type Block = {
  kind: 'heading' | 'subheading' | 'paragraph' | 'list'
  // One line, or one for each item of a list.
  lines: Piece[][]
}

export function parseAnswer(text: string): Block[] {
  let count = 0

  function line(text: string): Piece[] {
    const pieces: Piece[] = []
    // A word can carry on past the end of a key term, as in "**hypothesis**."
    let open = false
    text.split(/\*\*(.+?)\*\*/g).forEach((part, index) => {
      const term = index % 2 === 1
      for (const chunk of part.split(/(\s+)/)) {
        if (chunk === '') continue
        if (/^\s/.test(chunk)) {
          pieces.push({ text: ' ', term })
          open = false
          continue
        }
        if (!open) count += 1
        pieces.push({ text: chunk, term, word: count - 1 })
        open = true
      }
    })
    return pieces
  }

  return text
    .trim()
    .split(/\n{2,}/)
    .map((block): Block => {
      if (block.startsWith('### ')) return { kind: 'subheading', lines: [line(block.slice(4))] }
      if (block.startsWith('## ')) return { kind: 'heading', lines: [line(block.slice(3))] }
      const rows = block.split('\n')
      if (rows.every((row) => row.startsWith('- '))) return { kind: 'list', lines: rows.map((row) => line(row.slice(2))) }
      return { kind: 'paragraph', lines: [line(block)] }
    })
}

// How many of parseAnswer's words a piece of answer text holds: its marks
// (## headings, - list items, **terms**) are not words. The voice uses it to
// follow along on screen.
export function countAnswerWords(text: string): number {
  const visibleText = formatLaTeXDelimiters(text)
    .replace(/(^|\n)[ \t]*```math[^\n]*\n[\s\S]*?^[ \t]*```[ \t]*(?=\n|$)/gim, ' formula ')
    .replace(/\$\$[\s\S]*?\$\$/g, ' formula ')
    .replace(/\$[^$\n]*?\$/g, ' formula ');
  return visibleText
    .split(/\s+/)
    .filter((token) => token !== '' && !/^(#{1,6}|-)$/.test(token) && token.replace(/\*\*/g, '') !== '')
    .length
}

/** Estimates a visible answer word from a clip's actual playback position. */
export function playbackWordIndex(wordCount: number, durationMs: number, positionMs: number): number {
  if (wordCount <= 0) return -1;
  if (durationMs <= 0 || positionMs >= durationMs) return wordCount - 1;
  const progress = Math.max(0, positionMs) / durationMs;
  return Math.min(wordCount - 1, Math.floor(progress * wordCount));
}

export type SpeechSegment = {
  kind: 'text' | 'formula';
  visible: string;
  spoken: string;
}

/** Maps actual normalized-SPICOR playback time onto the answer's rendered segments. */
export function playbackSegmentIndex(
  startWord: number,
  segments: SpeechSegment[],
  durationMs: number,
  positionMs: number,
): number {
  if (!segments.length) return startWord;
  const weighted = segments.map((segment) => {
    const visibleWeight = segment.kind === 'formula'
      ? 1
      // Use the same rules as the renderer and chunk start calculation. Raw segment
      // text can include Markdown syntax (heading/list/emphasis markers), which
      // should not advance the displayed word index even though Piper omits it.
      : countAnswerWords(segment.visible);
    const spokenWords = segment.spoken.split(/\s+/).filter(Boolean);
    const spokenWeight = spokenWords.reduce(
      (sum, word) => sum + estimatedWordDuration(word),
      0,
    );
    return {
      ...segment,
      spokenWeight,
      visibleWeight: Math.max(1, visibleWeight),
    };
  });
  const total = weighted.reduce((sum, segment) => sum + segment.spokenWeight, 0);
  if (total <= 0 || durationMs <= 0) return startWord;

  const progress = Math.max(0, Math.min(positionMs / durationMs, 1));
  const elapsedSpeech = progress * total;
  let cursor = startWord;
  let spokenCursor = 0;
  for (const segment of weighted) {
    const end = spokenCursor + segment.spokenWeight;
    if (elapsedSpeech < end || end === total) {
      if (segment.kind === 'formula') return cursor;
      const localProgress = segment.spokenWeight
        ? Math.max(0, Math.min((elapsedSpeech - spokenCursor) / segment.spokenWeight, 1))
        : 0;
      return Math.min(
        cursor + segment.visibleWeight - 1,
        cursor + Math.floor(localProgress * segment.visibleWeight),
      );
    }
    cursor += segment.visibleWeight;
    spokenCursor = end;
  }
  return Math.min(cursor - 1, startWord);
}

// Piper does not return word timestamps. Use a phonetic-length estimate to avoid
// assigning the same playback time to "a" and a long spoken formula word. The
// audio playhead still controls progress; this only distributes each clip's real
// duration across its normalized speech.
function estimatedWordDuration(word: string): number {
  const letters = word.toLocaleLowerCase().replace(/[^\p{L}\p{N}]/gu, '');
  if (!letters) return 0.25;
  const syllables = letters.match(/[aeiouy]+/g)?.length ?? 1;
  const punctuationPause = /[.!?;:,]$/.test(word)
    ? (/[.!?]$/.test(word) ? 0.65 : 0.3)
    : 0;
  return Math.max(1, syllables) + punctuationPause;
}
