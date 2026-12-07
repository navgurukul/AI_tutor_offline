import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AnswerReveal } from './answerReveal';

let frames: Map<number, FrameRequestCallback>;
let nextFrame: number;
let visibility: DocumentVisibilityState;
let documentEvents: EventTarget;

function frame() {
  const callbacks = [...frames.values()];
  frames.clear();
  for (const callback of callbacks) callback(0);
}

beforeEach(() => {
  frames = new Map();
  nextFrame = 0;
  visibility = 'visible';
  documentEvents = new EventTarget();
  vi.stubGlobal('document', {
    get visibilityState() { return visibility; },
    addEventListener: documentEvents.addEventListener.bind(documentEvents),
    removeEventListener: documentEvents.removeEventListener.bind(documentEvents),
  });
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
    const id = ++nextFrame;
    frames.set(id, callback);
    return id;
  });
  vi.stubGlobal('cancelAnimationFrame', (id: number) => frames.delete(id));
});

afterEach(() => vi.unstubAllGlobals());

describe('answer reveal', () => {
  it('reveals a burst in order, one delta per frame, and finishes after the last', async () => {
    const shown: string[] = [];
    const reveal = new AnswerReveal((text) => shown.push(text), new AbortController().signal);
    for (const text of ['Hello,', '  **world**.', '\n', ' Next!']) reveal.push(text);
    let finished = false;
    const done = reveal.finish().then(() => { finished = true; });

    frame();
    expect(shown).toEqual(['Hello,']);
    await Promise.resolve();
    expect(finished).toBe(false);
    frame();
    frame();
    frame();
    await done;
    expect(shown.join('')).toBe('Hello,  **world**.\n Next!');
    reveal.dispose();
  });

  it('discards pending text on withdrawal or cancellation and resolves waiters', async () => {
    const shown: string[] = [];
    const controller = new AbortController();
    const reveal = new AnswerReveal((text) => shown.push(text), controller.signal);
    reveal.push('First');
    reveal.push(' unsafe');
    frame();
    const done = reveal.finish();
    reveal.clear();
    await done;
    frame();
    expect(shown).toEqual(['First']);

    reveal.push(' replacement');
    controller.abort();
    await reveal.finish();
    frame();
    expect(shown).toEqual(['First']);
    reveal.dispose();
  });

  it('does not stall completion when the page becomes hidden', async () => {
    const shown: string[] = [];
    const reveal = new AnswerReveal((text) => shown.push(text), new AbortController().signal);
    reveal.push('One');
    reveal.push(' two');
    const done = reveal.finish();
    visibility = 'hidden';
    documentEvents.dispatchEvent(new Event('visibilitychange'));
    await done;
    expect(shown).toEqual(['One two']);
    expect(frames.size).toBe(0);
    reveal.dispose();
  });
});
