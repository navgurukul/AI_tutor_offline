import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// The repo has no DOM or React test renderer, so this runs the hook on a tiny hook runtime.
const rt = vi.hoisted(() => ({
  slots: [] as unknown[],
  effects: [] as { deps?: unknown[]; cleanup?: unknown }[],
  pending: [] as (() => void)[],
  i: 0,
  e: 0,
  dirty: false,
}));

vi.mock('react', () => {
  const same = (a?: unknown[], b?: unknown[]) => !!a && !!b && a.every((x, k) => Object.is(x, b[k]));
  return {
    useState: <T,>(init: T) => {
      const k = rt.i++;
      if (!(k in rt.slots)) rt.slots[k] = init;
      return [
        rt.slots[k] as T,
        (v: T) => {
          rt.slots[k] = v;
          rt.dirty = true;
        },
      ];
    },
    useRef: <T,>(init: T) => {
      const k = rt.i++;
      if (!(k in rt.slots)) rt.slots[k] = { current: init };
      return rt.slots[k];
    },
    useCallback: <T,>(fn: T, deps: unknown[]) => {
      const k = rt.i++;
      const prev = rt.slots[k] as { fn: T; deps: unknown[] } | undefined;
      if (prev && same(prev.deps, deps)) return prev.fn;
      rt.slots[k] = { fn, deps };
      return fn;
    },
    useSyncExternalStore: (_s: unknown, get: () => unknown) => get(),
    useEffect: (fn: () => unknown, deps?: unknown[]) => {
      const k = rt.e++;
      const prev = rt.effects[k];
      if (prev && same(prev.deps, deps)) return;
      rt.pending.push(() => {
        (prev?.cleanup as (() => void) | undefined)?.();
        rt.effects[k] = { deps, cleanup: fn() };
      });
      rt.effects[k] = { deps: undefined, cleanup: prev?.cleanup };
    },
  };
});

import type { MicCapture } from './micCapture';
import { useTranscriber } from './useTranscriber';

// Injects fake engines by stubbing what openDictation's browser engines call.
const cap: MicCapture = { stop: vi.fn(), close: vi.fn() };
let release: (c: MicCapture) => void = () => undefined;
vi.mock('./onDeviceSpeech', () => ({
  onDeviceSpeech: { chooseEngine: async () => ({ engine: 'sherpa', reason: 't' }), reportFailure: vi.fn() },
}));
vi.mock('./micCapture', () => ({
  openMicCapture: () => new Promise<MicCapture>((r) => (release = r)),
}));
vi.mock('./webSpeechCapture', () => ({
  openWebSpeechCapture: vi.fn(),
  WEB_SPEECH_FAILED: 'x',
  WebSpeechUnavailable: class extends Error {},
}));
vi.mock('../../shared/utils/ttsHelper', () => ({ cancelSpeech: vi.fn() }));

const win = new EventTarget();
const doc = Object.assign(new EventTarget(), { hidden: false, hasFocus: () => false, querySelectorAll: () => [] });

function render() {
  let result: ReturnType<typeof useTranscriber>;
  const run = () => {
    for (let n = 0; n < 10; n++) {
      rt.i = 0;
      rt.e = 0;
      rt.dirty = false;
      result = useTranscriber(() => undefined);
      const effects = rt.pending.splice(0);
      effects.forEach((f) => f());
      if (!rt.dirty && !effects.length) break;
    }
  };
  run();
  return { get: () => result, run };
}

const tick = () => new Promise((r) => setTimeout(r, 0));

describe('useTranscriber leaving the window', () => {
  beforeEach(() => {
    rt.slots = [];
    rt.effects = [];
    rt.pending = [];
    (cap.stop as ReturnType<typeof vi.fn>).mockClear();
    (cap.close as ReturnType<typeof vi.fn>).mockClear();
    vi.stubGlobal('window', Object.assign(win, { setTimeout, clearTimeout }));
    vi.stubGlobal('document', doc);
    doc.hidden = false;
  });

  afterEach(() => {
    // Unmount: gives the mic back for the next test.
    rt.effects.forEach((e) => (e.cleanup as (() => void) | undefined)?.());
  });

  it('stops the mic once when blur and a hidden page arrive together', async () => {
    const h = render();
    void h.get().start();
    h.run();
    await tick();
    release(cap);
    await tick();
    h.run();
    expect(h.get().status).toBe('listening');

    win.dispatchEvent(new Event('blur'));
    doc.hidden = true;
    doc.dispatchEvent(new Event('visibilitychange'));
    h.run();

    expect(cap.stop).toHaveBeenCalledTimes(1);
    expect(h.get().status).toBe('stopping');
  });

  it('closes the capture and goes idle when the window is left while starting', async () => {
    const h = render();
    void h.get().start();
    h.run();
    await tick();
    expect(h.get().status).toBe('starting');

    win.dispatchEvent(new Event('blur'));
    h.run();
    expect(h.get().status).toBe('idle');

    release(cap);
    await tick();
    expect(cap.close).toHaveBeenCalled();
  });
});
