import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { connectSttStream } from '../../api/ws';
import { latestEngine, recordEngine } from './lastEngine';
import { openMicCapture } from './micCapture';

vi.mock('../../api/ws', () => ({ connectSttStream: vi.fn() }));

const connect = vi.mocked(connectSttStream);

class FakeAudioContext {
  static last: FakeAudioContext;
  state = 'running';
  sampleRate = 16000;
  destination = {};
  audioWorklet = { addModule: vi.fn(async () => undefined) };
  closed = false;

  constructor() {
    FakeAudioContext.last = this;
  }
  addEventListener() {}
  resume() {
    return Promise.resolve();
  }
  close() {
    this.closed = true;
    return Promise.resolve();
  }
  createMediaStreamSource() {
    return { connect: vi.fn(), disconnect: vi.fn() };
  }
}

class FakeWorkletNode {
  port = { onmessage: null };
  connect() {}
  disconnect() {}
}

describe('openMicCapture', () => {
  const track = {
    id: 'mic',
    readyState: 'live',
    stop: vi.fn(),
    getSettings: () => ({}),
    addEventListener: () => undefined,
  };

  beforeEach(() => {
    vi.spyOn(console, 'info').mockImplementation(() => undefined);
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    track.stop.mockClear();
    connect.mockReset();
    vi.stubGlobal('navigator', {
      mediaDevices: {
        getUserMedia: async () => ({ getTracks: () => [track], getAudioTracks: () => [track] }),
      },
    });
    vi.stubGlobal('AudioContext', FakeAudioContext);
    vi.stubGlobal('AudioWorkletNode', FakeWorkletNode);
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('opens the stream in the language it was asked for', async () => {
    connect.mockResolvedValue({
      readyState: 1,
      bufferedAmount: 0,
      sendAudio: () => true,
      stop: () => undefined,
      close: () => undefined,
    });
    const onMessage = vi.fn();
    const { signal } = new AbortController();

    await openMicCapture(onMessage, signal, { lang: 'hi-IN' });

    expect(connect).toHaveBeenCalledWith(expect.any(Function), signal, 'hi-IN');
  });

  it('notes which model the backend said is listening, for the developer panel', async () => {
    recordEngine('sherpa', 'language pack downloading');
    connect.mockImplementation(async (onMessage) => {
      onMessage({ type: 'ready', model: 'indic-conformer-int8', sample_rate: 16000 });
      return {
        readyState: 1,
        bufferedAmount: 0,
        sendAudio: () => true,
        stop: () => undefined,
        close: () => undefined,
      };
    });

    await openMicCapture(() => undefined);

    expect(latestEngine()).toEqual({
      engine: 'sherpa',
      reason: 'language pack downloading',
      model: 'indic-conformer-int8',
    });
  });

  it('fails the dictation when the stream never gets ready, and lets go of the microphone', async () => {
    connect.mockRejectedValue(new Error('Speech service did not become ready.'));

    await expect(openMicCapture(() => undefined)).rejects.toThrow(
      'Speech service did not become ready.',
    );

    expect(track.stop).toHaveBeenCalled();
    expect(FakeAudioContext.last.closed).toBe(true);
  });
});
