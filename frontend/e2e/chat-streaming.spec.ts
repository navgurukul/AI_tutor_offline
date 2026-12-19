import { expect, test } from '@playwright/test';

const PROFILE = 'e4b7c2a19f3d4e6b8a0c5d7f9e1b3a26';
const SESSION = '5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e';
const TURN = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
const ANSWER = 'Inertia keeps an object moving until an outside force changes its motion.';

for (const mode of [
  { label: 'Online', switchable: true, enabled: true, online: true },
  { label: 'Offline', switchable: true, enabled: false, online: false },
  { label: 'Reconnecting', switchable: true, enabled: true, online: false },
  { label: 'Online', switchable: false, enabled: false, online: true },
]) {
test(`word reveal follows ${mode.label} mode (switchable: ${mode.switchable})`, async ({ page }) => {
  const profile = {
    profile_id: PROFILE, name: 'Asha', avatar: null, class_level: 9,
    created_at: '2026-01-01T00:00:00Z', onboarded_at: '2026-01-01T00:00:00Z',
    interests: [], hobbies: [], favourite_games: [], movie_preferences: [], notes: [],
    explain_style: 'short', preferences_status: 'complete',
    privacy: { version: '2026-11-25-draft', choice: 'skipped', answered_at: '2026-01-01T00:00:00Z' },
  };
  await page.addInitScript((profileId) => {
    localStorage.setItem('ai_tutor_active_profile_id', profileId);
    const samples: Array<{ text: string; time: number }> = [];
    (window as unknown as { answerSamples: typeof samples }).answerSamples = samples;
    const sample = (time: number) => {
      const words = document.querySelectorAll('[data-inspect="TutorAnswer"] [data-word-index]');
      const text = Array.from(words, (word) => word.textContent?.trim() ?? '').join(' ');
      if (text && samples.at(-1)?.text !== text) samples.push({ text, time });
      requestAnimationFrame(sample);
    };
    requestAnimationFrame(sample);
  }, PROFILE);

  await page.route('**/api/v2/**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/v2/profiles') {
      await route.fulfill({ json: { profiles: [profile], has_more: false } });
    } else if (url.pathname === '/api/v2/online') {
      await route.fulfill({ json: {
        switchable: mode.switchable, enabled: mode.enabled, online: mode.online,
      } });
    } else if (url.pathname.endsWith('/sessions') && route.request().method() === 'GET') {
      await route.fulfill({ json: { sessions: [], has_more: false } });
    } else if (url.pathname.endsWith('/turns') && route.request().method() === 'POST') {
      const events: Array<[string, object]> = [
        ['turn.started', {
          turn_id: TURN, session_id: SESSION, profile_id: PROFILE, seq: 1, subject: null,
          class_level: 9, new_session: true, model: 'fake', created_at: '2026-01-01T00:00:00Z',
        }],
        ['retrieval.completed', { sources: [], context_chars: 0, retrieval_ms: 0, follow_up: false }],
        ...ANSWER.match(/\s*\S+/g)!.map((text): [string, object] => ['answer.delta', { text }]),
        ['answer.completed', { turn_id: TURN, answer: ANSWER, finish_reason: 'stop', model: 'fake' }],
      ];
      await route.fulfill({
        contentType: 'text/event-stream',
        body: events.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`).join(''),
      });
    } else {
      await route.fulfill({ status: 404 });
    }

  });
  await page.route('**/api/setup/status', (route) => route.fulfill({ status: 404 }));
  await page.route('**/health', (route) => route.fulfill({ status: 200 }));
  await page.goto('/#/profiles');
  await page.getByRole('button', { name: 'Asha, Class 9' }).click();
  await expect(page.locator('[data-inspect="OnlineStatus"]')).toHaveText(mode.label);
  await page.getByRole('button', { name: 'Type Your Question' }).click();
  await page.getByRole('textbox', { name: 'Your question' }).fill('What is inertia?');
  await page.getByRole('textbox', { name: 'Your question' }).press('Enter');

  await expect(page.getByRole('article', { name: "Tutor's answer" })).toContainText(ANSWER);
  const samples = await page.evaluate(() =>
    (window as unknown as { answerSamples: Array<{ text: string; time: number }> }).answerSamples,
  );
  expect(samples.length).toBeGreaterThan(2);
  expect(samples.some(({ text }) => text.length < ANSWER.length && ANSWER.startsWith(text))).toBe(true);
  const gaps = samples.slice(1).map((sample, index) => sample.time - samples[index]!.time);
  if (mode.online) expect(Math.min(...gaps)).toBeLessThan(80);
  else expect((samples.at(-1)!.time - samples[0]!.time) / gaps.length).toBeGreaterThanOrEqual(70);
});
}

for (const flow of ['retract', 'verify', 'error'] as const) {
test(`provisional words remain visual only: ${flow}`, async ({ page }) => {
  const profile = {
    profile_id: PROFILE, name: 'Asha', avatar: null, class_level: 9,
    created_at: '2026-01-01T00:00:00Z', onboarded_at: '2026-01-01T00:00:00Z',
    interests: [], hobbies: [], favourite_games: [], movie_preferences: [], notes: [],
    explain_style: 'short', preferences_status: 'complete',
    privacy: { version: '2026-11-25-draft', choice: 'skipped', answered_at: '2026-01-01T00:00:00Z' },
  };
  await page.addInitScript((profileId) => {
    localStorage.setItem('ai_tutor_active_profile_id', profileId);
    const originalFetch = window.fetch;
    window.fetch = (input, init) => {
      if (typeof input !== 'string' || !input.endsWith('/turns') || init?.method !== 'POST') {
        return originalFetch(input, init);
      }
      const body = new ReadableStream<Uint8Array>({
        start(controller) {
          Object.assign(window, {
            sendTurnEvent: (name: string, data: object) => {
              controller.enqueue(new TextEncoder().encode(`event: ${name}\ndata: ${JSON.stringify(data)}\n\n`));
            },
            closeTurn: () => controller.close(),
          });
        },
      });
      return Promise.resolve(new Response(body, {
        status: 200, headers: { 'Content-Type': 'text/event-stream' },
      }));
    };
  }, PROFILE);
  const speechRequests: string[] = [];
  await page.route('**/api/v1/speech/**', async (route) => {
    speechRequests.push(route.request().postData() ?? '');
    await route.abort();
  });
  await page.route('**/api/v2/**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/v2/profiles') {
      await route.fulfill({ json: { profiles: [profile], has_more: false } });
    } else if (url.pathname === '/api/v2/online') {
      await route.fulfill({ json: { switchable: true, enabled: false, online: false } });
    } else if (url.pathname.endsWith('/sessions') && route.request().method() === 'GET') {
      await route.fulfill({ json: { sessions: [], has_more: false } });
    } else {
      await route.fulfill({ status: 404 });
    }
  });
  await page.route('**/api/setup/status', (route) => route.fulfill({ status: 404 }));
  await page.route('**/health', (route) => route.fulfill({ status: 200 }));
  await page.goto('/#/profiles');
  await page.getByRole('button', { name: 'Asha, Class 9' }).click();
  await page.getByRole('button', { name: 'Type Your Question' }).click();
  await page.getByRole('textbox', { name: 'Your question' }).fill('What is inertia?');
  await page.getByRole('textbox', { name: 'Your question' }).press('Enter');
  await page.waitForFunction(() => typeof Reflect.get(window, 'sendTurnEvent') === 'function');
  const send = async (name: string, data: object) => {
    await page.evaluate(({ name, data }) => Reflect.get(window, 'sendTurnEvent')(name, data), { name, data });
  };
  await send('turn.started', {
    turn_id: TURN, session_id: SESSION, profile_id: PROFILE, seq: 1, subject: null,
    class_level: 9, new_session: true, model: 'fake', created_at: '2026-01-01T00:00:00Z',
  });
  const preview = flow === 'verify' ? 'Inertia keeps an object' : 'This text may be';
  await send('answer.provisional', { text: preview });
  const answer = page.locator('[data-inspect="TutorAnswer"]');
  await expect(answer.locator('div[aria-hidden="true"]')).toContainText(preview);
  await expect(answer.locator('span.visually-hidden')).not.toContainText(preview);
  expect(speechRequests.join(' ')).not.toContain(preview);

  if (flow === 'error') {
    await send('error', { type: 'about:blank', title: 'Error', status: 500, code: 'TEST', detail: 'Error' });
    await expect(answer).not.toContainText(preview);
    await page.evaluate(() => Reflect.get(window, 'closeTurn')());
    return;
  }
  if (flow === 'retract') {
    await send('answer.retract', { reason: 'dropped' });
    await expect(answer).not.toContainText(preview);
  }
  await send('answer.delta', { text: ANSWER });
  await send('answer.completed', { turn_id: TURN, answer: ANSWER, finish_reason: 'stop', model: 'fake' });
  await page.evaluate(() => Reflect.get(window, 'closeTurn')());
  await expect(answer).toContainText(ANSWER);
  if (flow === 'retract') await expect(answer).not.toContainText(preview);
  else expect((await answer.textContent())?.match(/Inertia/g)).toHaveLength(1);
});
}
