import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { SttMessage } from './micCapture';
import type { RecognitionConstructor, RecognitionResultEvent } from './onDeviceSpeech';
import {
  openWebSpeechCapture,
  WEB_SPEECH_FAILED,
  WebSpeechUnavailable,
  type WebSpeechCaptureOptions,
} from './webSpeechCapture';

// Chrome's recognizer as the capture sees it. The test plays Chrome's side with the helpers below.
class FakeRecognition {
  static instances: FakeRecognition[] = [];
  static available = async () => 'available';

  lang = '';
  continuous = false;
  interimResults = false;
  maxAlternatives = 0;
  onstart: (() => void) | null = null;
  onresult: ((event: RecognitionResultEvent) => void) | null = null;
  onerror: ((event: { error: string }) => void) | null = null;
  onend: (() => void) | null = null;
  starts = 0;
  stops = 0;
  aborts = 0;
  #processLocally = false;
  #unspokenPunctuation = false;

  constructor() {
    FakeRecognition.instances.push(this);
  }

  get processLocally() {
    return this.#processLocally;
  }
  set processLocally(value: boolean) {
    this.#processLocally = value;
  }
  get unspokenPunctuation() {
    return this.#unspokenPunctuation;
  }
  set unspokenPunctuation(value: boolean) {
    this.#unspokenPunctuation = value;
  }

  start() {
    this.starts += 1;
  }
  stop() {
    this.stops += 1;
  }
  abort() {
    this.aborts += 1;
  }

  started() {
    this.onstart?.();
  }
  /** Every result of the session so far, final and interim, as Chrome sends them. */
  heard(...transcripts: string[]) {
    this.onresult?.({ results: transcripts.map((transcript) => [{ transcript }]) });
  }
  failed(error: string) {
    this.onerror?.({ error });
  }
  ended() {
    this.onend?.();
  }
}

const Recognition = FakeRecognition as unknown as RecognitionConstructor;

function open(options: WebSpeechCaptureOptions = {}, signal?: AbortSignal) {
  const messages: SttMessage[] = [];
  const opening = openWebSpeechCapture((message) => messages.push(message), signal, {
    Recognition,
    micPermission: async () => 'granted',
    now: () => Date.now(),
    ...options,
  });
  const recognition = FakeRecognition.instances.at(-1);
  if (!recognition) throw new Error('No recognizer was created.');
  return { messages, opening, recognition };
}

describe('openWebSpeechCapture', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    FakeRecognition.instances = [];
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('listens in the language it is asked for, on the laptop', () => {
    const { recognition } = open({ lang: 'hi-IN' });

    expect(recognition.lang).toBe('hi-IN');
    expect(recognition.processLocally).toBe(true);
  });

  it('asks Chrome for continuous en-US dictation on the laptop, with punctuation', async () => {
    const { opening, recognition } = open();

    expect(recognition.lang).toBe('en-US');
    expect(recognition.processLocally).toBe(true);
    expect(recognition.continuous).toBe(true);
    expect(recognition.interimResults).toBe(true);
    expect(recognition.maxAlternatives).toBe(1);
    expect(recognition.unspokenPunctuation).toBe(true);
    expect(recognition.starts).toBe(1);
    recognition.started();
    await expect(opening).resolves.toEqual({ stop: expect.any(Function), close: expect.any(Function) });
  });

  it('never starts a recognizer that does not take processLocally', async () => {
    class CloudRecognition extends FakeRecognition {
      override get processLocally() {
        return false;
      }
      override set processLocally(_value: boolean) {}
    }
    const opening = openWebSpeechCapture(() => undefined, undefined, {
      Recognition: CloudRecognition as unknown as RecognitionConstructor,
    });

    await expect(opening).rejects.toMatchObject({ reason: 'unsupported' });
    expect(FakeRecognition.instances[0]?.starts).toBe(0);
  });

  it('sends the words as they come, and one final when the student taps again', async () => {
    const { messages, opening, recognition } = open();
    recognition.started();
    const capture = await opening;

    recognition.heard('What is');
    recognition.heard('What is photosynthesis?');
    recognition.heard('What is photosynthesis?', 'And why');
    capture.stop();
    expect(recognition.stops).toBe(1);
    recognition.heard('What is photosynthesis?', 'And why is it important?');
    recognition.ended();

    expect(messages).toEqual([
      { type: 'partial', text: 'What is' },
      { type: 'partial', text: 'What is photosynthesis?' },
      { type: 'partial', text: 'What is photosynthesis? And why' },
      { type: 'partial', text: 'What is photosynthesis? And why is it important?' },
      {
        type: 'final',
        text: 'What is photosynthesis? And why is it important?',
        reason: 'stop',
        duration_ms: 0,
        decode_ms: 0,
      },
    ]);
  });

  it('listens on when Chrome ends its session at a pause, keeping the words heard', async () => {
    const { messages, opening, recognition } = open();
    recognition.started();
    await opening;

    recognition.heard('Why does a compass');
    recognition.failed('no-speech');
    recognition.ended();
    expect(recognition.starts).toBe(1);
    await vi.advanceTimersByTimeAsync(250);
    expect(recognition.starts).toBe(2);

    recognition.started();
    recognition.heard('needle move');
    expect(messages.at(-1)).toEqual({ type: 'partial', text: 'Why does a compass needle move' });
  });

  it('ends after 10 s without new words; the same words again do not count', async () => {
    const { messages, opening, recognition } = open();
    recognition.started();
    await opening;

    recognition.heard('What is a cell');
    await vi.advanceTimersByTimeAsync(9_000);
    recognition.heard('What is a cell');
    await vi.advanceTimersByTimeAsync(1_000);
    expect(recognition.stops).toBe(1);
    recognition.ended();

    expect(messages.at(-1)).toMatchObject({ type: 'final', text: 'What is a cell', reason: 'silence' });
  });

  it('ends at 30 s, Sherpa\'s longest question', async () => {
    const { messages, opening, recognition } = open({ endSilenceMs: 60_000 });
    recognition.started();
    await opening;

    recognition.heard('A very long question');
    await vi.advanceTimersByTimeAsync(30_000);
    expect(recognition.stops).toBe(1);
    recognition.ended();

    expect(messages.at(-1)).toMatchObject({ type: 'final', reason: 'max_length', duration_ms: 30_000 });
  });

  it('still sends the final, and lets go of the microphone, when Chrome never ends the session after a tap', async () => {
    const { messages, opening, recognition } = open();
    recognition.started();
    const capture = await opening;

    recognition.heard("Ohm's law");
    capture.stop();
    await vi.advanceTimersByTimeAsync(2_000);

    expect(messages.at(-1)).toEqual({
      type: 'final',
      text: "Ohm's law",
      reason: 'stop',
      duration_ms: 2_000,
      decode_ms: 2_000,
    });
    expect(recognition.aborts).toBe(1);
  });

  it('lets go of the microphone when the student taps while Chrome is starting its next session', async () => {
    const { messages, opening, recognition } = open();
    recognition.started();
    const capture = await opening;

    recognition.heard('Why does a compass');
    recognition.ended();
    await vi.advanceTimersByTimeAsync(250);
    expect(recognition.starts).toBe(2); // asked to start, and not started yet
    capture.stop();

    expect(messages.at(-1)).toMatchObject({ type: 'final', text: 'Why does a compass', reason: 'stop' });
    expect(recognition.aborts).toBe(1);
  });

  it('turns down the tap with the reason when the pack is not ready, so Sherpa can take it', async () => {
    const { messages, opening, recognition } = open();

    recognition.failed('language-not-supported');

    await expect(opening).rejects.toBeInstanceOf(WebSpeechUnavailable);
    await expect(opening).rejects.toMatchObject({ reason: 'language-not-supported' });
    expect(recognition.aborts).toBe(1);
    expect(messages).toEqual([]);
  });

  it('gives up when Chrome does not start once the microphone is allowed', async () => {
    const { opening } = open();
    const rejected = expect(opening).rejects.toMatchObject({ reason: 'start-timeout' });

    await vi.advanceTimersByTimeAsync(5_000);
    await rejected;
  });

  it('waits as long as the student takes to answer the microphone prompt', async () => {
    const { opening, recognition } = open({ micPermission: async () => 'prompt' });

    await vi.advanceTimersByTimeAsync(60_000);
    recognition.started();
    await expect(opening).resolves.toBeDefined();
  });

  it('reports a failure mid-dictation so Sherpa can carry on, and then goes quiet', async () => {
    const { messages, opening, recognition } = open();
    recognition.started();
    await opening;

    recognition.heard('What is');
    recognition.failed('aborted');
    recognition.heard('What is a late word');
    recognition.ended();
    await vi.advanceTimersByTimeAsync(60_000);

    expect(messages).toEqual([
      { type: 'partial', text: 'What is' },
      { type: 'error', code: WEB_SPEECH_FAILED, detail: 'aborted' },
    ]);
    expect(recognition.aborts).toBe(1);
  });

  it('drops the dictation without a word on close', async () => {
    const { messages, opening, recognition } = open();
    recognition.started();
    const capture = await opening;

    capture.close();
    recognition.heard('late words');
    recognition.ended();
    await vi.advanceTimersByTimeAsync(60_000);

    expect(recognition.aborts).toBe(1);
    expect(messages).toEqual([]);
  });

  it('cancels a start that has not happened yet', async () => {
    const controller = new AbortController();
    const { opening, recognition } = open({ micPermission: async () => 'prompt' }, controller.signal);

    controller.abort();

    await expect(opening).rejects.toMatchObject({ name: 'AbortError' });
    expect(recognition.aborts).toBe(1);
  });
});
