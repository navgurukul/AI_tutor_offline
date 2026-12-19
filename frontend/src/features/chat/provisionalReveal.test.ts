import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AnswerReveal } from './answerReveal';

let frames: Map<number, FrameRequestCallback>;
let frameId: number;

function frame(time: number) {
  const callbacks = [...frames.values()];
  frames.clear();
  for (const callback of callbacks) callback(time);
}

beforeEach(() => {
  frames = new Map();
  frameId = 0;
  const events = new EventTarget();
  vi.stubGlobal('document', {
    visibilityState: 'visible',
    addEventListener: events.addEventListener.bind(events),
    removeEventListener: events.removeEventListener.bind(events),
  });
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
    frames.set(++frameId, callback);
    return frameId;
  });
  vi.stubGlobal('cancelAnimationFrame', (id: number) => frames.delete(id));
});

afterEach(() => vi.unstubAllGlobals());

describe('provisional reveal', () => {
  it('uses the configured interval and continues pending words after verification', () => {
    const shown: Array<[string, boolean]> = [];
    const reveal = new AnswerReveal((text, provisional) => shown.push([text, provisional]), new AbortController().signal, 80);
    for (const word of ['Current', ' flows', ' through', ' a']) reveal.push(word, true);

    frame(0);
    frame(79);
    expect(shown).toEqual([['Current', true]]);
    reveal.verifyProvisional();
    reveal.push(' conductor');
    frame(80);
    frame(160);
    frame(240);
    frame(320);
    expect(shown).toEqual([
      ['Current', true], [' flows', false], [' through', false], [' a', false],
      [' conductor', false],
    ]);
    reveal.dispose();
  });

  it('discards the unrevealed provisional queue immediately on retraction', () => {
    const shown: string[] = [];
    const reveal = new AnswerReveal((text) => shown.push(text), new AbortController().signal, 80);
    for (const word of ['Current', ' flows', ' through']) reveal.push(word, true);
    frame(0);
    reveal.clear();
    frame(80);
    expect(shown).toEqual(['Current']);
    reveal.push('Safe');
    frame(81);
    expect(shown).toEqual(['Current', 'Safe']);
    reveal.dispose();
  });
});
