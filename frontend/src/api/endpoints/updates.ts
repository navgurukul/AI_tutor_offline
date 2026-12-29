import { getJson, postJson } from '../httpClient';
import { send } from '../http';

export interface UpdatePreference {
  automatic_enabled: boolean;
}

export interface UpdateResult {
  status: string;
  message?: string;
  version?: string;
  staged_version?: string;
}

export const getUpdatePreference = () => getJson<UpdatePreference>('/api/v2/updates');

export async function setAutomaticUpdates(automatic_enabled: boolean): Promise<UpdatePreference> {
  const response = await send('/api/v2/updates', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({ automatic_enabled }),
  });
  return (await response.json()) as UpdatePreference;
}

export const checkForUpdates = () => postJson<UpdateResult>('/api/v2/updates/check', {});
export const downloadUpdate = () => postJson<UpdateResult>('/api/v2/updates/download', {});
