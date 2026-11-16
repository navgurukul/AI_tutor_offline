import { send } from '../http';

/** Whether the next question will be answered online (by DeepSeek), as the backend sees it. */
export async function getOnline(): Promise<boolean> {
  const response = await send('/api/v2/online', { headers: { Accept: 'application/json' } });
  const body = (await response.json()) as { online?: unknown };
  return body.online === true;
}
