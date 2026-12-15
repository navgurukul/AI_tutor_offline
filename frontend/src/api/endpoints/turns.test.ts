import { afterEach, describe, expect, it, vi } from 'vitest';

import { askQuestion } from './turns';
import type { TurnEvent } from './turns';

const PROFILE = 'e4b7c2a19f3d4e6b8a0c5d7f9e1b3a26';
const SESSION = '5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e';
const TURN = 'a'.repeat(32);
const STARTED = {
  turn_id: TURN,
  session_id: SESSION,
  profile_id: PROFILE,
  seq: 1,
  subject: null,
  class_level: 9,
  new_session: true,
  model: 'test',
  created_at: '2026-10-13T08:30:44.848432Z',
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('question endpoints', () => {
  it('starts the backend session with the first question and receives its id from turn.started', async () => {
    const fetchMock = vi.fn(async () =>
      new Response(`id: 1\nevent: turn.started\ndata: ${JSON.stringify(STARTED)}\n\n`, {
        headers: { 'Content-Type': 'text/event-stream' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const events: TurnEvent[] = [];
    for await (const event of askQuestion(
      PROFILE,
      null,
      { question: 'What is inertia?', input_mode: 'text', subject: 'science' },
      new AbortController().signal,
    )) {
      events.push(event);
    }

    expect(fetchMock).toHaveBeenCalledWith(`/api/v2/profiles/${PROFILE}/turns`, expect.anything());
    const init = (fetchMock.mock.calls[0] as unknown[])[1] as RequestInit;
    expect(JSON.parse(String(init.body))).toEqual({
      question: 'What is inertia?',
      input_mode: 'text',
      subject: 'science',
    });
    expect(events).toEqual([{ type: 'turn.started', data: STARTED }]);
  });

  it('sends follow-up questions to the selected profile and session', async () => {
    const fetchMock = vi.fn(async () =>
      new Response(`id: 1\nevent: turn.started\ndata: ${JSON.stringify({ ...STARTED, new_session: false })}\n\n`, {
        headers: { 'Content-Type': 'text/event-stream' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    for await (const _event of askQuestion(
      PROFILE,
      SESSION,
      { question: 'Why?', input_mode: 'text' },
      new AbortController().signal,
    )) {
      expect(_event.type).toBe('turn.started');
    }

    expect(fetchMock).toHaveBeenCalledWith(
      `/api/v2/profiles/${PROFILE}/sessions/${SESSION}/turns`,
      expect.anything(),
    );
  });

  it('yields each text delta before the stream ends, without changing its whitespace', async () => {
    let controller!: ReadableStreamDefaultController<Uint8Array>;
    const body = new ReadableStream<Uint8Array>({
      start(value) { controller = value; },
    });
    vi.stubGlobal('fetch', vi.fn(async () => new Response(body, {
      headers: { 'Content-Type': 'text/event-stream' },
    })));
    const stream = askQuestion(
      PROFILE, SESSION, { question: 'q', input_mode: 'text' }, new AbortController().signal,
    );
    const encoder = new TextEncoder();
    const send = (text: string) => controller.enqueue(encoder.encode(
      `event: answer.delta\ndata: ${JSON.stringify({ text })}\n\n`,
    ));

    send('First,');
    expect((await stream.next()).value).toEqual({ type: 'answer.delta', data: { text: 'First,' } });
    send('\n  second.');
    expect((await stream.next()).value).toEqual({
      type: 'answer.delta', data: { text: '\n  second.' },
    });
    controller.close();
    expect((await stream.next()).done).toBe(true);
  });
});

describe('guardrail events', () => {
  it('passes provisional and nonterminal retract events through', async () => {
    const body = [
      ['answer.provisional', { text: 'Inertia is the tendency' }],
      ['answer.retract', { reason: 'dropped' }],
      ['answer.delta', { text: 'A safe sentence.' }],
    ].map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join('');
    const fetchMock = vi.fn(async () => new Response(body, {
      headers: { 'Content-Type': 'text/event-stream' },
    }));
    vi.stubGlobal('fetch', fetchMock);

    const events: TurnEvent[] = [];
    for await (const event of askQuestion(PROFILE, SESSION, { question: 'q', input_mode: 'text' }, new AbortController().signal)) {
      events.push(event);
    }

    expect(events.map((event) => event.type)).toEqual([
      'answer.provisional', 'answer.retract', 'answer.delta',
    ]);
    const init = (fetchMock.mock.calls[0] as unknown[])[1] as RequestInit;
    expect(new Headers(init.headers).get('X-AI-Tutor-Provisional')).toBe('1');
  });

  it('passes support.card, personal_details.noted and answer.withdrawn through', async () => {
    const card = { language: 'en', title: 't', message: 'm', helplines: [], trusted_adult: 'a', spoken: 's' };
    const body = [
      ['turn.started', STARTED],
      ['personal_details.noted', { note: 'No need to share personal details.', kinds: ['phone'] }],
      ['support.card', { card }],
      ['answer.withdrawn', { replacement: 'Taken back.', reason: 'blocked' }],
    ]
      .map(([event, data], i) => `id: ${i + 1}\nevent: ${event}\ndata: ${JSON.stringify(data)}\n\n`)
      .join('');
    vi.stubGlobal('fetch', vi.fn(async () => new Response(body, { headers: { 'Content-Type': 'text/event-stream' } })));

    const types: string[] = [];
    for await (const event of askQuestion(PROFILE, SESSION, { question: 'q', input_mode: 'text' }, new AbortController().signal)) {
      types.push(event.type);
    }

    expect(types).toEqual(['turn.started', 'personal_details.noted', 'support.card', 'answer.withdrawn']);
  });
});
