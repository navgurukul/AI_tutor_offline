import { expect, test, type Page } from '@playwright/test';

const PROFILE = 'e4b7c2a19f3d4e6b8a0c5d7f9e1b3a26';
const SESSION = '5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e';
const TURN = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
const PREVIEW = 'Current flows through a';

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
          Object.assign(window, {
            sendEvent: (name: string, data: object) =>
              controller.enqueue(new TextEncoder().encode(`event: ${name}\ndata: ${JSON.stringify(data)}\n\n`)),
            closeStream: () => controller.close(),
          });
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

async function verifyPreview(page: Page) {
  await page.evaluate(() => {
    for (const text of ['Current', ' flows', ' through', ' a']) {
      Reflect.get(window, 'sendEvent')('answer.delta', { text });
    }
  });
}

test('verification during preview preserves existing word nodes and continues revealing', async ({ page }) => {
  await openStream(page);
  await send(page, 'answer.provisional', { text: PREVIEW });
  const words = page.locator('[data-inspect="TutorAnswer"] [data-word-index]');
  await expect(words).toHaveCount(1);
  expect(await words.first().evaluate((element) => element.closest('[aria-hidden="true"]') !== null)).toBe(true);
  await page.evaluate(() => {
    const word = document.querySelector('[data-inspect="TutorAnswer"] [data-word-index="0"]');
    const wrapper = word?.closest('div[aria-hidden]');
    Reflect.set(window, 'firstPreviewWord', word);
    Reflect.set(window, 'firstWordAnimation', word?.getAnimations()[0]);
    Reflect.set(window, 'previewWrapper', wrapper);
    Reflect.set(window, 'previewAnimation', wrapper?.getAnimations()[0]);
  });
  expect(await page.evaluate(() => Boolean(Reflect.get(window, 'firstWordAnimation')))).toBe(true);
  await verifyPreview(page);
  await send(page, 'answer.delta', { text: ' conductor' });
  await expect(words).toHaveCount(5);
  expect(await words.allTextContents()).toEqual(['Current ', 'flows ', 'through ', 'a ', 'conductor ']);
  expect(await page.evaluate(() =>
    Reflect.get(window, 'firstPreviewWord') === document.querySelector('[data-inspect="TutorAnswer"] [data-word-index="0"]'),
  )).toBe(true);
  expect(await page.evaluate(() => {
    const wrapper = document.querySelector('[data-inspect="TutorAnswer"] [data-word-index="0"]')?.closest('div');
    return wrapper === Reflect.get(window, 'previewWrapper')?.querySelector('div')
      && Reflect.get(window, 'previewWrapper')?.getAnimations()[0] === Reflect.get(window, 'previewAnimation')
      && Reflect.get(window, 'firstPreviewWord')?.getAnimations()[0] === Reflect.get(window, 'firstWordAnimation');
  })).toBe(true);
  expect(await words.first().evaluate((element) => element.closest('[aria-hidden="true"]') === null)).toBe(true);
});

test('retraction during the preview removes shown and queued words', async ({ page }) => {
  await openStream(page);
  await send(page, 'answer.provisional', { text: PREVIEW });
  const answer = page.locator('[data-inspect="TutorAnswer"]');
  await expect(answer.locator('[data-word-index]')).toHaveCount(1);
  await send(page, 'answer.retract', { reason: 'dropped' });
  await page.waitForTimeout(300);
  await expect(answer).not.toContainText('Current');
  await expect(answer).not.toContainText('flows');
  await send(page, 'answer.delta', { text: 'Safe' });
  await expect(answer).toContainText('Safe');
});

test('withdrawal removes the preview and pending words', async ({ page }) => {
  await openStream(page);
  await send(page, 'answer.provisional', { text: PREVIEW });
  const answer = page.locator('[data-inspect="TutorAnswer"]');
  await expect(answer.locator('[data-word-index]')).toHaveCount(1);
  await send(page, 'answer.withdrawn', { replacement: 'A safe replacement.', reason: 'blocked' });
  await expect(answer).toContainText('A safe replacement.');
  await page.waitForTimeout(300);
  await expect(answer).not.toContainText('flows');
});

test('starting a new chat cancels a preview without revealing queued words', async ({ page }) => {
  await openStream(page);
  await send(page, 'answer.provisional', { text: PREVIEW });
  await expect(page.locator('[data-inspect="TutorAnswer"] [data-word-index]')).toHaveCount(1);
  await page.getByRole('button', { name: 'New Chat' }).click();
  await page.waitForTimeout(300);
  await expect(page.locator('[data-inspect="TutorAnswer"]')).toHaveCount(0);
});

test('a stream error clears an unfinished preview', async ({ page }) => {
  await openStream(page);
  await send(page, 'answer.provisional', { text: PREVIEW });
  const answer = page.locator('[data-inspect="TutorAnswer"]');
  await expect(answer.locator('[data-word-index]')).toHaveCount(1);
  await send(page, 'error', { type: 'about:blank', title: 'Error', status: 500, code: 'TEST', detail: 'Error' });
  await page.waitForTimeout(300);
  await expect(answer).not.toContainText('Current');
  await expect(answer).not.toContainText('flows');
});

test('a short answer without preview follows the normal path', async ({ page }) => {
  await openStream(page);
  await send(page, 'answer.delta', { text: 'Yes.' });
  await send(page, 'answer.completed', { turn_id: TURN, answer: 'Yes.', finish_reason: 'stop', model: 'fake' });
  await expect(page.locator('[data-inspect="TutorAnswer"]')).toContainText('Yes.');
  await expect(page.locator('[data-inspect="TutorAnswer"] div[aria-hidden="true"]')).toHaveCount(0);
});

for (const withPreview of [true, false]) {
  test(`follows growing answer and respects manual scroll-up (preview ${withPreview})`, async ({ page }) => {
    await page.setViewportSize({ width: 900, height: 520 });
    await openStream(page);
    if (withPreview) {
      await send(page, 'answer.provisional', { text: PREVIEW });
      await expect(page.locator('[data-inspect="TutorAnswer"] [data-word-index]')).toHaveCount(1);
      await verifyPreview(page);
    }
    await page.evaluate(({ withPreview }) => {
      if (!withPreview) Reflect.get(window, 'sendEvent')('answer.delta', { text: 'Current' });
      for (let i = 0; i < 40; i++) {
        Reflect.get(window, 'sendEvent')('answer.delta', { text: ` longword${i}abcdefghijklmnop` });
      }
    }, { withPreview });
    const scroller = page.locator('[role="log"]').locator('..');
    await expect.poll(async () => scroller.evaluate((element) => element.scrollHeight - element.clientHeight)).toBeGreaterThan(100);
    await expect.poll(async () => scroller.evaluate((element) =>
      element.scrollHeight - element.clientHeight - element.scrollTop,
    )).toBeLessThan(5);
    await scroller.evaluate((element) => {
      element.scrollTop = 0;
      element.dispatchEvent(new Event('scroll'));
    });
    await page.waitForTimeout(400);
    expect(await scroller.evaluate((element) => element.scrollTop)).toBeLessThan(10);
  });
}
