import { describe, expect, it } from 'vitest';

import { readEvents, SseParser, type ServerSentEvent } from './sse';

// As tutor-api writes it: fields in FastAPI's order, a keep-alive comment between events.
const STREAM =
  'event: turn.started\ndata: {"turn_id":"t1"}\nid: 1\n\n' +
  ': ping\n\n' +
  'event: answer.delta\ndata: {"text":" magnetic field"}\nid: 2\n\n';

const EVENTS: ServerSentEvent[] = [
  { event: 'turn.started', data: '{"turn_id":"t1"}', id: '1' },
  { event: 'answer.delta', data: '{"text":" magnetic field"}', id: '2' },
];

describe('SseParser', () => {
  it('reads events and skips comments', () => {
    expect(new SseParser().push(STREAM)).toEqual(EVENTS);
  });

  it('gives the same events wherever the stream is split into two chunks', () => {
    for (let cut = 0; cut <= STREAM.length; cut++) {
      const parser = new SseParser();
      const events = [...parser.push(STREAM.slice(0, cut)), ...parser.push(STREAM.slice(cut))];
      expect(events, `split at ${cut}`).toEqual(EVENTS);
    }
  });

  it('gives the same events when every character arrives on its own', () => {
    const parser = new SseParser();
    expect([...STREAM].flatMap((char) => parser.push(char))).toEqual(EVENTS);
  });

  it('accepts CRLF line endings, even when a chunk ends between CR and LF', () => {
    const crlf = STREAM.replaceAll('\n', '\r\n');
    for (let cut = 0; cut <= crlf.length; cut++) {
      const parser = new SseParser();
      const events = [...parser.push(crlf.slice(0, cut)), ...parser.push(crlf.slice(cut))];
      expect(events, `split at ${cut}`).toEqual(EVENTS);
    }
  });

  it('holds an event until its blank line arrives', () => {
    const parser = new SseParser();
    expect(parser.push('event: answer.delta\ndata: {"text":"A"}\n')).toEqual([]);
    expect(parser.push('\n')).toEqual([{ event: 'answer.delta', data: '{"text":"A"}', id: null }]);
  });

  it('joins multi-line data and names unnamed events "message"', () => {
    expect(new SseParser().push('data: first\ndata: second\n\n')).toEqual([
      { event: 'message', data: 'first\nsecond', id: null },
    ]);
  });
});

describe('readEvents', () => {
  it('decodes text whose characters are split between chunks', async () => {
    const bytes = new TextEncoder().encode('event: answer.delta\ndata: चुंबक\n\n');
    const middleOfACharacter = bytes.length - 6;
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(bytes.slice(0, middleOfACharacter));
        controller.enqueue(bytes.slice(middleOfACharacter));
        controller.close();
      },
    });

    const events: ServerSentEvent[] = [];
    for await (const event of readEvents(body)) events.push(event);

    expect(events).toEqual([{ event: 'answer.delta', data: 'चुंबक', id: null }]);
  });
});
