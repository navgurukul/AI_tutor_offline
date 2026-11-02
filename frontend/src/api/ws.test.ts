import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { connectSttStream, parseSttMessage, sttStreamUrl } from './ws';

describe('STT WebSocket API', () => {
  it('uses same-origin ws and wss URLs', () => {
    expect(sttStreamUrl('http://localhost:5173')).toBe('ws://localhost:5173/api/v1/speech/stt/stream');
    expect(sttStreamUrl('https://tutor.example')).toBe('wss://tutor.example/api/v1/speech/stt/stream');
  });

  it('parses typed server events and rejects malformed wire messages', () => {
    expect(parseSttMessage('{"type":"partial","text":"hello"}')).toEqual({ type: 'partial', text: 'hello' });
    expect(parseSttMessage('{"type":"error","code":"STT_IDLE_TIMEOUT","detail":"No audio received."}'))
      .toEqual({ type: 'error', code: 'STT_IDLE_TIMEOUT', detail: 'No audio received.' });
    expect(() => parseSttMessage('{"type":"final","text":"hello","reason":"unknown"}'))
      .toThrow('Speech service sent an invalid event.');
  });
});

class FakeSocket extends EventTarget {
  static OPEN = 1;
  static CONNECTING = 0;
  static last: FakeSocket;
  readyState = FakeSocket.OPEN;
  bufferedAmount = 0;
  binaryType = '';
  sent: string[] = [];

  constructor() {
    super();
    FakeSocket.last = this;
    setTimeout(() => this.dispatchEvent(new Event('open')), 0);
  }
  send(data: string) {
    this.sent.push(data);
    setTimeout(() => {
      const ready = JSON.stringify({ type: 'ready', model: 'm', sample_rate: 16000 });
      this.dispatchEvent(new MessageEvent('message', { data: ready }));
    }, 0);
  }
  close() {}
}

describe('connectSttStream', () => {
  beforeEach(() => {
    vi.stubGlobal('WebSocket', FakeSocket);
    vi.stubGlobal('window', { location: { origin: 'http://127.0.0.1:5173' }, setTimeout, clearTimeout });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('starts in English unless it is asked for another language', async () => {
    const started = () => JSON.parse(FakeSocket.last.sent[0] ?? '{}');

    await connectSttStream(() => undefined);
    expect(started().language).toBe('en-IN');

    await connectSttStream(() => undefined, undefined, 'hi-IN');
    expect(started()).toEqual({
      type: 'start',
      sample_rate: 16000,
      language: 'hi-IN',
    });
  });
});
