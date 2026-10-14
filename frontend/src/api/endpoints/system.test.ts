import { afterEach, describe, expect, it, vi } from 'vitest';

import { getSystemInfo } from './system';

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('system info', () => {
  it('reads the version from the backend', async () => {
    const info = { app_version: '0.1.0+e612ab0', api_version: 'v1', packaged: true, models: {} };
    const fetchMock = vi.fn(
      async () => new Response(JSON.stringify(info), { status: 200, headers: { 'Content-Type': 'application/json' } }),
    );
    vi.stubGlobal('fetch', fetchMock);

    await expect(getSystemInfo()).resolves.toEqual(info);
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/system/info', expect.anything());
  });
});
