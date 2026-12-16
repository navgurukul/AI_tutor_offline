import { expect, test, type Page } from '@playwright/test';

const PROFILE = 'e4b7c2a19f3d4e6b8a0c5d7f9e1b3a26';
const SESSION = '5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e';
const TURN = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';

async function openStream(page: Page) {
  const profile = {
    profile_id: PROFILE, name: 'Asha', avatar: null, class_level: 9,
    created_at: '2026-01-01T00:00:00Z', onboarded_at: '2026-01-01T00:00:00Z',
    interests: [], hobbies: [], favourite_games: [], movie_preferences: [], notes: [],
    explain_style: 'short', preferences_status: 'complete',
    privacy: { version: '2026-11-25-draft', choice: 'skipped', answered_at: '2026-01-01T00:00:00Z' },
  };
  await page.addInitScript((profileId) => {
    localStorage.setItem('ai_tutor_active_profile_id', profileId);
    const fetchOriginal = window.fetch;
    window.fetch = (input, init) => {
      if (typeof input !== 'string' || !input.endsWith('/turns') || init?.method !== 'POST') {
        return fetchOriginal(input, init);
      }
      return Promise.resolve(new Response(new ReadableStream<Uint8Array>({
        start(controller) {
          init.signal?.addEventListener('abort', () =>
            controller.error(new DOMException('Aborted', 'AbortError')), { once: true });
          Reflect.set(window, 'sendEvent', (name: string, data: object) =>
            controller.enqueue(new TextEncoder().encode(`event: ${name}\ndata: ${JSON.stringify(data)}\n\n`)));
        },
      }), { headers: { 'Content-Type': 'text/event-stream' } }));
    };
  }, PROFILE);
  await page.route('**/api/v2/**', (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/v2/profiles') return route.fulfill({ json: { profiles: [profile], has_more: false } });
    if (path === '/api/v2/online') return route.fulfill({ json: { switchable: true, enabled: false, online: false } });
    if (path.endsWith('/sessions') && route.request().method() === 'GET') {
      return route.fulfill({ json: { sessions: [], has_more: false } });
    }
    return route.fulfill({ status: 404 });
  });
  await page.route('**/api/v1/speech/**', (route) => route.abort());
  await page.route('**/api/setup/status', (route) => route.fulfill({ status: 404 }));
  await page.route('**/health', (route) => route.fulfill({ status: 200 }));
  await page.goto('/#/profiles');
  await page.getByRole('button', { name: 'Asha, Class 9' }).click();
  await page.getByRole('button', { name: 'Voice On' }).click();
  await page.getByRole('button', { name: 'Type Your Question' }).click();
  await page.getByRole('textbox', { name: 'Your question' }).fill('What is current?');
  await page.getByRole('textbox', { name: 'Your question' }).press('Enter');
  await page.waitForFunction(() => typeof Reflect.get(window, 'sendEvent') === 'function');
  await send(page, 'turn.started', {
    turn_id: TURN, session_id: SESSION, profile_id: PROFILE, seq: 1, subject: null,
    class_level: 9, new_session: true, model: 'fake', created_at: '2026-01-01T00:00:00Z',
  });
}

async function send(page: Page, name: string, data: object) {
  await page.evaluate(({ name, data }) => Reflect.get(window, 'sendEvent')(name, data), { name, data });
}

test('cumulative events reveal once and verification keeps the same word node', async ({ page }) => {
  await openStream(page);
  await send(page, 'answer.provisional', { text: 'Current ' });
  const words = page.locator('[data-inspect="TutorAnswer"] [data-word-index]');
  await expect(words).toHaveCount(1);
  await page.evaluate(() => Reflect.set(window, 'firstWord', document.querySelector('[data-word-index="0"]')));
  await send(page, 'answer.provisional', { text: 'Current flows ' });
  await expect(words).toHaveCount(2);
  await send(page, 'answer.provisional', { text: 'Current flows through ' });
  await expect(words).toHaveCount(3);
  expect(await words.allTextContents()).toEqual(['Current ', 'flows ', 'through ']);
  expect(await words.first().evaluate((word) => Boolean(word.closest('[aria-hidden="true"]')))).toBe(true);
  for (const text of ['Current', ' flows', ' through', ' ']) await send(page, 'answer.delta', { text });
  await expect.poll(() => words.first().evaluate((word) => word.closest('[aria-hidden="true"]'))).toBeNull();
  expect(await page.evaluate(() =>
    Reflect.get(window, 'firstWord') === document.querySelector('[data-word-index="0"]'),
  )).toBe(true);
  await expect(words).toHaveCount(3);
});

test('verified text replaces a differing cumulative preview', async ({ page }) => {
  await openStream(page);
  await send(page, 'answer.provisional', { text: 'Great ' });
  await send(page, 'answer.provisional', { text: 'Great question! ' });
  const answer = page.locator('[data-inspect="TutorAnswer"]');
  await expect(answer).toContainText('Great');
  await send(page, 'answer.delta', { text: 'Inertia resists change.' });
  await expect(answer).toContainText('Inertia resists change.');
  await expect(answer).not.toContainText('Great');
});

test('a shared verified prefix keeps its existing node when the rest differs', async ({ page }) => {
  await openStream(page);
  await send(page, 'answer.provisional', { text: 'Current flows ' });
  const words = page.locator('[data-inspect="TutorAnswer"] [data-word-index]');
  await expect(words).toHaveCount(2);
  await page.evaluate(() => Reflect.set(window, 'firstWord', document.querySelector('[data-word-index="0"]')));
  await send(page, 'answer.delta', { text: 'Current changes direction.' });
  await expect(page.locator('[data-inspect="TutorAnswer"]')).toContainText('Current changes direction.');
  expect(await page.evaluate(() =>
    Reflect.get(window, 'firstWord') === document.querySelector('[data-word-index="0"]'),
  )).toBe(true);
});
