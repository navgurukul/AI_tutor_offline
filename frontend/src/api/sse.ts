/** One Server-Sent Event: its `event:` name, its `data:` lines joined, and the last `id:` seen. */
export interface ServerSentEvent {
  event: string;
  data: string;
  id: string | null;
}

/**
 * Turns text into events by the parsing rules of the SSE spec. Chunks can split the stream
 * anywhere, even inside a line, so incomplete lines wait for the next chunk.
 */
export class SseParser {
  private pending = '';
  private event = '';
  private data: string[] = [];
  private id: string | null = null;

  push(chunk: string): ServerSentEvent[] {
    let text = this.pending + chunk;
    // A CR at the very end may be the first half of a CRLF, so it waits for the next chunk.
    const heldCr = text.endsWith('\r');
    if (heldCr) text = text.slice(0, -1);
    const lines = text.split(/\r\n|\r|\n/);
    this.pending = (lines.pop() ?? '') + (heldCr ? '\r' : '');

    const events: ServerSentEvent[] = [];
    for (const line of lines) {
      const event = this.readLine(line);
      if (event) events.push(event);
    }
    return events;
  }

  private readLine(line: string): ServerSentEvent | null {
    if (line === '') return this.dispatch();
    if (line.startsWith(':')) return null; // a comment, such as the `: ping` keep-alive
    const colon = line.indexOf(':');
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? '' : line.slice(colon + 1);
    if (value.startsWith(' ')) value = value.slice(1);

    if (field === 'event') this.event = value;
    else if (field === 'data') this.data.push(value);
    else if (field === 'id' && !value.includes('\0')) this.id = value;
    return null;
  }

  private dispatch(): ServerSentEvent | null {
    const event: ServerSentEvent = { event: this.event || 'message', data: this.data.join('\n'), id: this.id };
    const hasData = this.data.length > 0;
    this.event = '';
    this.data = [];
    return hasData ? event : null;
  }
}

/** Reads a response body as Server-Sent Events, yielding each as soon as it is complete. */
export async function* readEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<ServerSentEvent> {
  const parser = new SseParser();
  const decoder = new TextDecoder();
  const reader = body.getReader();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return;
      yield* parser.push(decoder.decode(value, { stream: true }));
    }
  } finally {
    // Stops the download if the caller leaves early. Harmless once the stream has ended or failed.
    await reader.cancel().catch(() => undefined);
  }
}
