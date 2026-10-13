import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  createSession,
  getBackendSession,
  listBackendSessions,
  listTurns,
  splitSpeechChunks,
  synthesizeSpeech,
} from './chatApi';

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('splitSpeechChunks', () => {
  it('returns a single chunk if text is within limit', () => {
    const text = 'Hello, this is a short sentence.';
    expect(splitSpeechChunks(text, 500)).toEqual([text]);
  });

  it('splits long text into sentence-bounded chunks under maxChars', () => {
    const s1 = 'First sentence is about science and nature.';
    const s2 = 'Second sentence explains the laws of motion in detail.';
    const s3 = 'Third sentence concludes our quick experiment today.';
    const combined = `${s1} ${s2} ${s3}`;

    const chunks = splitSpeechChunks(combined, 60);
    expect(chunks.length).toBeGreaterThan(1);
    for (const chunk of chunks) {
      expect(chunk.length).toBeLessThanOrEqual(60);
    }
    expect(chunks.join(' ')).toBe(combined);
  });

  it('handles empty text', () => {
    expect(splitSpeechChunks('')).toEqual([]);
    expect(splitSpeechChunks('   ')).toEqual([]);
  });
});

describe('synthesizeSpeech', () => {
  it('calls POST /api/v1/speech/tts with correct payload and headers', async () => {
    const mockBlob = new Blob(['wav-bytes'], { type: 'audio/wav' });
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(mockBlob, {
        status: 200,
        headers: {
          'Content-Type': 'audio/wav',
          'X-Audio-Duration-Ms': '1500',
          'X-Synthesis-Ms': '120',
        },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const blob = await synthesizeSpeech('Hello class 9 students', 0.85, 'turn-123', 2);
    expect(blob).toBeDefined();

    expect(fetchMock).toHaveBeenCalledWith('/api/v1/speech/tts', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'audio/wav',
        'X-Turn-Id': 'turn-123',
        'X-Chunk-Id': '2',
      },
      body: JSON.stringify({
        text: 'Hello class 9 students',
        speed: 0.85,
      }),
    });
  });
});

describe('sessions and turns endpoints in chatApi', () => {
  it('createSession sends POST /api/v1/sessions with profile', async () => {
    const sessionResponse = {
      session_id: 'abc12345678901234567890123456789',
      profile: { grade: 9, subject: 'science', display_name: 'Asha' },
      language: 'en-IN',
      turn_count: 0,
      preview: null,
      created_at: '2026-10-12T00:00:00Z',
      updated_at: '2026-10-12T00:00:00Z',
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(sessionResponse), {
        status: 201,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const session = await createSession({
      grade: 9,
      subject: 'science',
      display_name: 'Asha',
    });
    expect(session.session_id).toBe('abc12345678901234567890123456789');
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/sessions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({
        profile: { grade: 9, subject: 'science', display_name: 'Asha' },
      }),
    });
  });

  it('listBackendSessions sends GET /api/v1/sessions', async () => {
    const listResponse = { sessions: [] };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(listResponse), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const res = await listBackendSessions();
    expect(res.sessions).toEqual([]);
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/sessions', {
      method: 'GET',
      headers: { Accept: 'application/json' },
    });
  });

  it('getBackendSession sends GET /api/v1/sessions/:id', async () => {
    const sessionResponse = {
      session_id: 'session-id',
      profile: { grade: 10, subject: 'science' },
      language: 'en-IN',
      turn_count: 1,
      preview: 'What is motion?',
      created_at: '2026-10-12T00:00:00Z',
      updated_at: '2026-10-12T00:00:00Z',
    };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(sessionResponse), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const res = await getBackendSession('session-id');
    expect(res.session_id).toBe('session-id');
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/sessions/session-id', {
      method: 'GET',
      headers: { Accept: 'application/json' },
    });
  });

  it('listTurns sends GET /api/v1/sessions/:id/turns', async () => {
    const turnsResponse = { turns: [] };
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(turnsResponse), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const res = await listTurns('session-id');
    expect(res.turns).toEqual([]);
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/sessions/session-id/turns', {
      method: 'GET',
      headers: { Accept: 'application/json' },
    });
  });
});
