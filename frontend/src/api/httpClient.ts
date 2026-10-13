import { send, postJson, problemFrom, toProblem, ApiError } from './http';
import type { Problem } from './types';

export { send, postJson, problemFrom, toProblem, ApiError };
export type { Problem };

/** GET JSON from an endpoint. */
export async function getJson<T>(path: string): Promise<T> {
  const response = await send(path, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  return (await response.json()) as T;
}

/** PATCH JSON to an endpoint. */
export async function patchJson<T>(path: string, body: unknown): Promise<T> {
  const response = await send(path, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(body),
  });
  return (await response.json()) as T;
}

/** DELETE request expecting empty response (204). */
export async function deleteEmpty(path: string): Promise<void> {
  await send(path, {
    method: 'DELETE',
  });
}
