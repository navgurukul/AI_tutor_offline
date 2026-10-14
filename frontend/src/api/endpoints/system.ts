import { getJson } from '../httpClient';
import type { SystemInfo } from '../types';

/** Which app and models this is. The UI shows the version, so a tester can say which build they used. */
export function getSystemInfo(): Promise<SystemInfo> {
  return getJson<SystemInfo>('/api/v1/system/info');
}
