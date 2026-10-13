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
});
