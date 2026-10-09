import { afterEach, describe, expect, it, vi } from 'vitest';

import { ApiError, problemFrom, send, toProblem } from './httpClient';
import { paths } from './paths';

const LLM_LOADING = {
  type: 'urn:ai-tutor:error:llm-loading',
  title: 'The model is loading',
  status: 503,
  code: 'LLM_LOADING',
  detail: 'The tutor is still getting ready.',
  hint: 'Try again in a few seconds.',
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('problemFrom', () => {
  it('reads a problem+json body', async () => {
    const response = new Response(JSON.stringify(LLM_LOADING), {
      status: 503,
      headers: { 'Content-Type': 'application/problem+json' },
    });

    expect((await problemFrom(response)).problem).toEqual(LLM_LOADING);
  });

  it('describes a failure that has no problem body', async () => {
    const error = await problemFrom(new Response('Bad gateway', { status: 502 }));

    expect(error.problem).toMatchObject({ status: 502, code: 'INTERNAL' });
    expect(error.problem.detail).not.toBe('');
  });
});

describe('send', () => {
  it('reports a backend that cannot be reached', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));

    await expect(send(paths.sessions, {})).rejects.toMatchObject({
      problem: { code: 'UNREACHABLE' },
    });
  });

  it('passes a cancellation through instead of reporting it as a failure', async () => {
    const controller = new AbortController();
    controller.abort();
    const abortError = new DOMException('The user aborted a request.', 'AbortError');
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(abortError));

    await expect(send(paths.sessions, { signal: controller.signal })).rejects.toBe(abortError);
  });

  it('throws the problem from an error response', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response(JSON.stringify(LLM_LOADING), { status: 503 })),
    );

    const error = await send(paths.sessions, {}).catch((e: unknown) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect(toProblem(error)).toEqual(LLM_LOADING);
  });
});

describe('toProblem', () => {
  it('has something to say about any error', () => {
    expect(toProblem(new Error('boom'))).toMatchObject({ code: 'INTERNAL' });
  });
});
