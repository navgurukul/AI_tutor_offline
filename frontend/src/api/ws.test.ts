import { describe, expect, it } from 'vitest';

import { parseSttMessage, sttStreamUrl } from './ws';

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
