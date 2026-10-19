import { getJson } from '../httpClient';
import type { SystemInfo } from '../types';

/** The backend's version and the models it loaded; a speech model it could not load is null. */
export function getSystemInfo(): Promise<SystemInfo> {
  return getJson<SystemInfo>('/api/v1/system/info');
}
