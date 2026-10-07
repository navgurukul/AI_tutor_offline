import type { Problem } from './types';

/** A failed request. Carries the problem+json body the API sent (03 §5), or one made up here. */
export class ApiError extends Error {
  readonly problem: Problem;

  constructor(problem: Problem) {
    super(problem.detail);
    this.name = 'ApiError';
    this.problem = problem;
  }
}

const UNREACHABLE: Problem = {
  type: 'urn:ai-tutor:error:unreachable',
  title: "Can't reach the tutor",
  status: 0,
  code: 'UNREACHABLE',
  detail: "The tutor isn't responding.",
  hint: 'Make sure the AI Tutor app is running, then try again.',
};

const INTERNAL: Problem = {
  type: 'urn:ai-tutor:error:internal',
  title: 'Something went wrong',
  status: 500,
  code: 'INTERNAL',
  detail: 'Something went wrong.',
  hint: 'Please try again.',
};

/** fetch() that throws an ApiError when the backend can't be reached or answers with an error. */
export async function send(path: string, init: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch (error) {
    if (init.signal?.aborted) throw error; // the caller cancelled; not a failure
    throw new ApiError(UNREACHABLE);
  }
  if (!response.ok) throw await problemFrom(response);
  return response;
}

export async function postJson<T>(path: string, body: unknown): Promise<T> {
  const response = await send(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(body),
  });
  return (await response.json()) as T;
}

/** The error for a failed response: its problem+json body, or one describing its status. */
export async function problemFrom(response: Response): Promise<ApiError> {
  const body: unknown = await response.json().catch(() => null);
  if (isProblem(body)) return new ApiError(body);
  return new ApiError({ ...INTERNAL, status: response.status });
}

/** The problem behind any error, so the screen always has something to say. */
export function toProblem(error: unknown): Problem {
  return error instanceof ApiError ? error.problem : INTERNAL;
}

function isProblem(value: unknown): value is Problem {
  if (typeof value !== 'object' || value === null) return false;
  const { code, detail } = value as Partial<Problem>;
  return typeof code === 'string' && typeof detail === 'string';
}
