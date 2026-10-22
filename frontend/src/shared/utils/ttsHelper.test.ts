import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  cancelSpeech,
  prefetchPrompts,
  SharedAudioPlayer,
  speakText,
} from './ttsHelper';
import * as http from '../../api/http';

describe('ttsHelper backend TTS playback', () => {
  let mockSource: any;
  let mockContext: any;
  let sendSpy: any;

  beforeEach(() => {
    mockSource = {
      buffer: null,
      connect: vi.fn(),
      start: vi.fn(),
      stop: vi.fn(),
      onended: null,
    };

    mockContext = {
      state: 'running',
      resume: vi.fn().mockResolvedValue(undefined),
      destination: {},
      decodeAudioData: vi.fn().mockResolvedValue({
        duration: 1.5,
        length: 24000,
        sampleRate: 16000,
        numberOfChannels: 1,
      }),
      createBufferSource: vi.fn(() => mockSource),
    };

    class MockAudioContext {
      constructor() {
        return mockContext;
      }
    }

    (globalThis as any).window = {
      AudioContext: MockAudioContext,
    };

    // Mock send to return a fresh WAV blob on each call
    sendSpy = vi.spyOn(http, 'send').mockImplementation(() => {
      const fakeBlob = new Blob(['RIFFfakeaudioWAVE'], { type: 'audio/wav' });
      return Promise.resolve(new Response(fakeBlob));
    });
  });

  afterEach(() => {
    cancelSpeech();
    vi.restoreAllMocks();
    delete (globalThis as any).window;
  });

  it('calls /api/v1/speech/tts and plays audio via AudioContext', async () => {
    const onStart = vi.fn();
    const onEnd = vi.fn();

    const promise = speakText('Choose your avatar.', { onStart, onEnd });

    // Allow promise ticks for fetch and decode
    await new Promise((r) => setTimeout(r, 10));

    expect(sendSpy).toHaveBeenCalledWith(
      '/api/v1/speech/tts',
      expect.objectContaining({
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'audio/wav',
        },
        body: JSON.stringify({ text: 'Choose your avatar.', speed: 1.0 }),
      }),
    );

    expect(mockContext.decodeAudioData).toHaveBeenCalled();
    expect(mockSource.connect).toHaveBeenCalledWith(mockContext.destination);
    expect(mockSource.start).toHaveBeenCalled();
    expect(onStart).toHaveBeenCalled();

    // Trigger onended
    mockSource.onended?.();
    await promise;

    expect(onEnd).toHaveBeenCalled();
  });

  it('stops previously playing audio when speakText is called again', async () => {
    const player = new SharedAudioPlayer();

    void player.speak('First text');
    await new Promise((r) => setTimeout(r, 10));

    expect(mockSource.start).toHaveBeenCalled();

    const secondSource = {
      buffer: null,
      connect: vi.fn(),
      start: vi.fn(),
      stop: vi.fn(),
      onended: null,
    };
    mockContext.createBufferSource = vi.fn(() => secondSource);

    void player.speak('Second text');
    await new Promise((r) => setTimeout(r, 10));

    expect(mockSource.stop).toHaveBeenCalled();
  });

  it('cancelSpeech stops current playback', async () => {
    const player = new SharedAudioPlayer();

    void player.speak('Testing cancel');
    await new Promise((r) => setTimeout(r, 10));

    expect(mockSource.start).toHaveBeenCalled();

    player.stop();
    expect(mockSource.stop).toHaveBeenCalled();
  });

  it('prefetches prompts and caches them in memory', async () => {
    prefetchPrompts(['Who’s learning today?']);
    await new Promise((r) => setTimeout(r, 10));

    expect(sendSpy).toHaveBeenCalledWith(
      '/api/v1/speech/tts',
      expect.objectContaining({
        body: JSON.stringify({ text: 'Who’s learning today?', speed: 1.0 }),
      }),
    );
  });
});
