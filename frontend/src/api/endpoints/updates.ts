import { getJson, send } from '../httpClient';
import type { UpdateStatus } from '../types';

/** Whether a new version of MITRA is downloaded and ready (#149): `ready` means Update now. */
export function getUpdateStatus(): Promise<UpdateStatus> {
  return getJson<UpdateStatus>('/api/v2/updates');
}

/** Asks the launcher to restart MITRA on the version that is ready. 409 when none is. */
export async function applyUpdate(): Promise<void> {
  await send('/api/v2/updates/apply', { method: 'POST', headers: { Accept: 'application/json' } });
}
