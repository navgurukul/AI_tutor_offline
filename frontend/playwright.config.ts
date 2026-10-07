import { defineConfig } from '@playwright/test';

const CI = Boolean(process.env.CI);
// Set UI_PORT when 5173 is taken. A server already on the port is reused, so it must be this UI.
const UI_PORT = process.env.UI_PORT ?? '5173';

export default defineConfig({
  testDir: 'e2e',
  // One at a time: the backend runs one turn per laptop (02 §6).
  workers: 1,
  forbidOnly: CI,
  retries: CI ? 2 : 0,
  reporter: CI ? 'github' : 'list',
  use: {
    baseURL: `http://127.0.0.1:${UI_PORT}`,
    // The installed Chrome, which is what the app window runs in (ADR-0001).
    channel: 'chrome',
    trace: 'retain-on-failure',
  },
  webServer: [
    {
      command: 'uv run uvicorn ai_tutor.api.main:create_app --factory --port 8000',
      cwd: '../backend',
      url: 'http://127.0.0.1:8000/api/v1/sessions',
      reuseExistingServer: !CI,
    },
    {
      command: `pnpm dev --port ${UI_PORT}`,
      url: `http://127.0.0.1:${UI_PORT}`,
      reuseExistingServer: !CI,
    },
  ],
});
