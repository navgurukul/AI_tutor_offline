import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AnswerReveal } from './answerReveal';

let frames: Map<number, FrameRequestCallback>;
let nextFrame: number;
let visibility: DocumentVisibilityState;
let documentEvents: EventTarget;

function frame(timestamp = 0) {
  const callbacks = [...frames.values()];
  frames.clear();
  for (const callback of callbacks) callback(timestamp);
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

  it('respects the configured interval without delaying the first or an already-due word', () => {
    const shown: string[] = [];
    const reveal = new AnswerReveal((text) => shown.push(text), new AbortController().signal, 50);
    reveal.push('One');
    reveal.push(' two');
    frame(10);
    expect(shown).toEqual(['One']);
    frame(59);
    expect(shown).toEqual(['One']);
    frame(60);
    expect(shown).toEqual(['One', ' two']);

    reveal.push(' three');
    frame(200);
    expect(shown).toEqual(['One', ' two', ' three']);

    reveal.clear();
    reveal.push(' replacement');
    frame(201);
    expect(shown).toEqual(['One', ' two', ' three', ' replacement']);
    reveal.dispose();
  });

  it('updates the interval for an answer already in progress', () => {
    const shown: string[] = [];
    const reveal = new AnswerReveal((text) => shown.push(text), new AbortController().signal, 80);
    for (const text of ['One', ' two', ' three']) reveal.push(text);
    frame(0);
    frame(16);
    expect(shown).toEqual(['One']);
    reveal.setIntervalMs(0);
    frame(32);
    expect(shown).toEqual(['One', ' two']);
    reveal.setIntervalMs(80);
    frame(96);
    expect(shown).toEqual(['One', ' two']);
    frame(112);
    expect(shown).toEqual(['One', ' two', ' three']);
    reveal.dispose();
  });

  it('discards pending text on withdrawal or cancellation and resolves waiters', async () => {
    const shown: string[] = [];
    const controller = new AbortController();
    const reveal = new AnswerReveal((text) => shown.push(text), controller.signal, 50);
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
    const reveal = new AnswerReveal((text) => shown.push(text), new AbortController().signal, 50);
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

  it('rejects invalid intervals', () => {
    const signal = new AbortController().signal;
    for (const interval of [-1, NaN, Infinity]) {
      expect(() => new AnswerReveal(() => {}, signal, interval)).toThrow(RangeError);
    }
    const reveal = new AnswerReveal(() => {}, signal);
    expect(() => reveal.setIntervalMs(-1)).toThrow(RangeError);
    reveal.dispose();
  });
});
