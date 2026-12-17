// How loud the tutor's voice is right now, for the mascot's mouth. The answer's audio player
// registers a reader while it plays; with none (the browser's own voice, which can't be measured)
// there is no level, and the mouth keeps its plain talking loop.

type LevelReader = () => number;

let reader: LevelReader | null = null;

export function setVoiceLevelReader(next: LevelReader): void {
  reader = next;
}

export function clearVoiceLevelReader(old: LevelReader): void {
  if (reader === old) reader = null;
}

// The voice's loudness (RMS of the samples, 0 to 1), or null when no player can say.
export function readVoiceLevel(): number | null {
  return reader ? reader() : null;
}

// Below this the voice is silent (a pause, a breath); at FULL the mouth is fully open. Measured on
// Piper's default voice: gaps between words sit near 0.01, a typical syllable near 0.11 and the
// loudest tenth above 0.24.
const QUIET = 0.02;
const FULL = 0.3;

// How far the mouth opens (0 shut, 1 fully open) for a loudness. The square root opens it more on
// soft syllables, as a face does, rather than only on the loudest ones.
export function mouthOpening(level: number): number {
  const t = (level - QUIET) / (FULL - QUIET);
  return Math.sqrt(Math.min(1, Math.max(0, t)));
}
