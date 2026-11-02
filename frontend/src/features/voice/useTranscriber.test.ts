import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { latestEngine } from './lastEngine';
import { openMicCapture, type MicCapture } from './micCapture';
import {
  enginesFor,
  hindiEngines,
  openDictation,
  type DictationEngines,
} from './useTranscriber';
import { WebSpeechUnavailable } from './webSpeechCapture';

vi.mock('./micCapture', () => ({
  openMicCapture: vi.fn(async () => ({ stop: () => undefined, close: () => undefined })),
}));

const capture = (): MicCapture => ({ stop: vi.fn(), close: vi.fn() });

function engines(overrides: Partial<DictationEngines> = {}) {
  return {
    chooseEngine: vi.fn(async () => ({ engine: 'webspeech' as const, reason: 'test' })),
    openWebSpeech: vi.fn(async () => capture()),
    openSherpa: vi.fn(async () => capture()),
    reportFailure: vi.fn(),
    ...overrides,
  } satisfies DictationEngines;
}

describe('openDictation', () => {
  beforeEach(() => {
    // The engine log is for developers in the browser.
    vi.spyOn(console, 'info').mockImplementation(() => undefined);
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllEnvs();
  });

  it('dictates with Web Speech when its language pack is ready', async () => {
    const webSpeech = capture();
    const both = engines({ openWebSpeech: vi.fn(async () => webSpeech) });

    await expect(openDictation(() => undefined, new AbortController().signal, both)).resolves.toBe(webSpeech);
    expect(both.openSherpa).not.toHaveBeenCalled();
  });

  it('dictates with Sherpa straight away when Web Speech is not ready', async () => {
    const sherpa = capture();
    const both = engines({
      chooseEngine: vi.fn(async () => ({ engine: 'sherpa' as const, reason: 'language pack downloading' })),
      openSherpa: vi.fn(async () => sherpa),
    });

    await expect(openDictation(() => undefined, new AbortController().signal, both)).resolves.toBe(sherpa);
    expect(both.openWebSpeech).not.toHaveBeenCalled();
  });

  it('hands the same tap to Sherpa when Web Speech will not start', async () => {
    const sherpa = capture();
    const onMessage = vi.fn();
    const signal = new AbortController().signal;
    const both = engines({
      openWebSpeech: vi.fn(() => Promise.reject(new WebSpeechUnavailable('language-not-supported'))),
      openSherpa: vi.fn(async () => sherpa),
    });

    await expect(openDictation(onMessage, signal, both)).resolves.toBe(sherpa);
    expect(both.reportFailure).toHaveBeenCalledWith('language-not-supported');
    expect(both.openSherpa).toHaveBeenCalledWith(onMessage, signal);
  });

  it('records the engine each dictation went to, for the speech models panel', async () => {
    await openDictation(() => undefined, new AbortController().signal, engines());
    expect(latestEngine()).toEqual({ engine: 'webspeech', reason: 'test' });

    const failing = engines({
      openWebSpeech: vi.fn(() => Promise.reject(new WebSpeechUnavailable('start-timeout'))),
    });
    await openDictation(() => undefined, new AbortController().signal, failing);
    expect(latestEngine()).toEqual({
      engine: 'sherpa',
      reason: 'On-device Web Speech did not start (start-timeout).',
    });
  });

  it('opens nothing more when the student cancelled the start', async () => {
    const both = engines({
      openWebSpeech: vi.fn(() => Promise.reject(new DOMException('Cancelled.', 'AbortError'))),
    });
    await expect(openDictation(() => undefined, new AbortController().signal, both))
      .rejects.toMatchObject({ name: 'AbortError' });
    expect(both.openSherpa).not.toHaveBeenCalled();

    const controller = new AbortController();
    const chosenLate = engines({
      chooseEngine: vi.fn(async () => {
        controller.abort();
        return { engine: 'sherpa' as const, reason: 'test' };
      }),
    });
    await expect(openDictation(() => undefined, controller.signal, chosenLate))
      .rejects.toMatchObject({ name: 'AbortError' });
    expect(chosenLate.openSherpa).not.toHaveBeenCalled();
  });

  it('asks Hindi speech of the Hindi engines and everything else of the English ones', () => {
    expect(enginesFor('hi-IN')).toBe(hindiEngines);
    expect(enginesFor('en-IN')).not.toBe(hindiEngines);
  });

  it('asks the backend for Hindi when Chrome’s Hindi pack is not ready', async () => {
    const notReady = {
      ...hindiEngines,
      chooseEngine: vi.fn(async () => ({ engine: 'sherpa' as const, reason: 'language pack downloading' })),
    };
    const onMessage = vi.fn();
    const { signal } = new AbortController();

    await openDictation(onMessage, signal, notReady);

    expect(openMicCapture).toHaveBeenCalledWith(onMessage, signal, { lang: 'hi-IN' });
  });

  it('sends every Hindi dictation to the backend when VITE_HINDI_STT says so, and no English one', async () => {
    const onMessage = vi.fn();
    const { signal } = new AbortController();
    expect((await hindiEngines.chooseEngine()).reason).not.toContain('VITE_HINDI_STT');

    vi.stubEnv('VITE_HINDI_STT', 'backend');
    await openDictation(onMessage, signal, hindiEngines);

    expect(latestEngine()).toEqual({ engine: 'sherpa', reason: 'VITE_HINDI_STT=backend' });
    expect(openMicCapture).toHaveBeenLastCalledWith(onMessage, signal, { lang: 'hi-IN' });
    expect((await enginesFor('en-IN').chooseEngine()).reason).not.toContain('VITE_HINDI_STT');
  });

  it('asks the backend for English as it always did', async () => {
    const onMessage = vi.fn();
    const { signal } = new AbortController();
    const engines = enginesFor('en-IN');

    await engines.openSherpa(onMessage, signal);

    expect(openMicCapture).toHaveBeenLastCalledWith(onMessage, signal);
  });
});
