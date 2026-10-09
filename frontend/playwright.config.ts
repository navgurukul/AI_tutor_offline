import { defineConfig } from '@playwright/test';

// Ports of their own, so a test run never picks up the servers you develop with: the tests need
// the backend on its test profile, whose fake model answers at once and the same way every time.
const UI_PORT = 5180;
const API_PORT = 8010;

export default defineConfig({
  testDir: 'e2e',
  // One at a time: the backend runs one turn per laptop (02 §6).
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 2 : 0,
  reporter: process.env.CI ? 'github' : 'list',
  use: {
    baseURL: `http://127.0.0.1:${UI_PORT}`,
    // The installed Chrome, which is what the app window runs in (ADR-0001).
    channel: 'chrome',
    trace: 'retain-on-failure',
  },
  webServer: [
    {
      command: `uv run uvicorn ai_tutor.api.main:create_app --factory --port ${API_PORT}`,
      cwd: '../backend',
      env: { AITUTOR_PROFILE: 'profiles/test.toml' },
      url: `http://127.0.0.1:${API_PORT}/api/v1/sessions`,
      reuseExistingServer: false,
    },
    {
      command: `pnpm dev --port ${UI_PORT}`,
      env: { API_TARGET: `http://127.0.0.1:${API_PORT}` },
      url: `http://127.0.0.1:${UI_PORT}`,
      reuseExistingServer: false,
    },
  ],
});
