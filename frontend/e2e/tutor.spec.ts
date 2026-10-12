import { expect, test, type Page } from '@playwright/test';

// The stub backend's hardcoded answer (backend/src/ai_tutor/api/stubs.py).
const ANSWER_START = 'A wire carrying current';
const ANSWER_END = 'the needle swings the other way.';

const answer = (page: Page) => page.getByRole('article', { name: 'Answer' }).last();
const questionBox = (page: Page) => page.getByRole('textbox', { name: 'Your question' });

async function openTutor(page: Page) {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'What would you like to learn?' })).toBeVisible();
}

async function ask(page: Page, question: string) {
  await questionBox(page).fill(question);
  await questionBox(page).press('Enter');
}

/** Counts the sessions the page creates. */
function countSessions(page: Page): { count: number } {
  const sessions = { count: 0 };
  page.on('request', (request) => {
    if (request.method() === 'POST' && new URL(request.url()).pathname === '/api/v1/sessions') {
      sessions.count += 1;
    }
  });
  return sessions;
}

function sseEvent(id: number, event: string, data: unknown): string {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\nid: ${id}\n\n`;
}

test('asks a question by text and streams the answer with its source', async ({ page }) => {
  await openTutor(page);
  await expect(page.getByText('Class 10 Science').first()).toBeVisible();

  await ask(page, 'Why does a compass needle move near a wire?');

  await expect(page.getByText('Why does a compass needle move near a wire?')).toBeVisible();
  // Mid-answer: the first words are on screen and the answer can be stopped.
  await expect(answer(page)).toContainText(ANSWER_START);
  await expect(page.getByRole('button', { name: 'Stop' })).toBeVisible();
  // Finished: the whole answer, where to read more, and the box ready for the next question.
  await expect(answer(page)).toContainText(ANSWER_END);
  await expect(answer(page)).toContainText('Science, Class 10 pp. 196–197');
  await expect(page.getByRole('button', { name: 'Send' })).toBeVisible();
  await expect(questionBox(page)).toBeFocused();
});

test('keeps the full text stream moving while speech synthesis is still pending', async ({ page }) => {
  let releaseTts!: () => void;
  const pendingTts = new Promise<void>((resolve) => {
    releaseTts = resolve;
  });
  let ttsRequests = 0;
  await page.route('**/api/v1/speech/tts', async (route) => {
    ttsRequests += 1;
    await pendingTts;
    await route.fulfill({ status: 503, contentType: 'application/problem+json', body: '{}' });
  });
  await openTutor(page);

  await ask(page, 'Why does a compass needle move near a wire?');

  await expect.poll(() => ttsRequests).toBeGreaterThan(0);
  await expect(answer(page)).toContainText(ANSWER_END);
  await expect(page.getByRole('button', { name: 'Send' })).toBeVisible();
  await expect(page.getByRole('alert')).toBeHidden();

  releaseTts();
});

test('stops an answer midway', async ({ page }) => {
  await openTutor(page);
  await ask(page, 'What is a magnetic field?');
  await expect(answer(page)).toContainText(ANSWER_START);

  await page.getByRole('button', { name: 'Stop' }).click();

  await expect(answer(page)).toContainText('You stopped this answer.');
  const stoppedAt = await answer(page).textContent();
  await page.waitForTimeout(2_000); // longer than the stub takes to finish the answer
  await expect(answer(page)).toHaveText(stoppedAt ?? '');
  await expect(answer(page)).not.toContainText(ANSWER_END);
  await expect(page.getByRole('button', { name: 'Send' })).toBeVisible();
});

test('asks follow-up questions in the same session', async ({ page }) => {
  const sessions = countSessions(page);
  await openTutor(page);
  expect(sessions.count).toBe(0); // nothing is created until the first question

  await ask(page, 'What is a magnet?');
  await expect(answer(page)).toContainText(ANSWER_END);
  await ask(page, 'Can you explain that more simply?');

  await expect(page.getByRole('article', { name: 'Answer' })).toHaveCount(2);
  await expect(answer(page)).toContainText(ANSWER_END);
  expect(sessions.count).toBe(1);
});

test('starts a new chat in a new session', async ({ page }) => {
  const sessions = countSessions(page);
  await openTutor(page);
  await ask(page, 'What is a magnet?');
  await expect(answer(page)).toContainText(ANSWER_END);

  await page.getByRole('button', { name: 'New chat' }).click();

  await expect(page.getByRole('heading', { name: 'What would you like to learn?' })).toBeVisible();
  await expect(page.getByRole('article', { name: 'Answer' })).toHaveCount(0);
  await ask(page, 'What is a compass?');
  await expect(answer(page)).toContainText(ANSWER_END);
  expect(sessions.count).toBe(2);
});

test('says what went wrong when the model is unavailable', async ({ page }) => {
  await page.route('**/api/v1/sessions/*/turns', (route) =>
    route.fulfill({
      status: 503,
      contentType: 'application/problem+json',
      body: JSON.stringify({
        type: 'urn:ai-tutor:error:llm-unavailable',
        title: 'The model is not running',
        status: 503,
        code: 'LLM_UNAVAILABLE',
        detail: 'The AI model is not running.',
        hint: 'Close the tutor and open it again.',
      }),
    }),
  );
  await openTutor(page);

  await ask(page, 'What is a magnet?');

  const banner = page.getByRole('alert');
  await expect(banner).toContainText('The AI model is not running.');
  await expect(banner).toContainText('Close the tutor and open it again.');
  await expect(answer(page)).toContainText("This answer couldn't be finished.");
  await banner.getByRole('button', { name: 'Dismiss' }).click();
  await expect(banner).toBeHidden();
});

test('keeps the partial answer when the answer fails midway', async ({ page }) => {
  await page.route('**/api/v1/sessions/*/turns', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'text/event-stream',
      body:
        sseEvent(1, 'answer.delta', { text: 'A wire carrying' }) +
        sseEvent(2, 'error', {
          type: 'urn:ai-tutor:error:llm-timeout',
          title: 'The model stopped responding',
          status: 504,
          code: 'LLM_TIMEOUT',
          detail: 'The tutor stopped answering.',
          hint: 'Please ask again.',
        }),
    }),
  );
  await openTutor(page);

  await ask(page, 'What is a magnet?');

  await expect(answer(page)).toContainText('A wire carrying');
  await expect(answer(page)).toContainText("This answer couldn't be finished.");
  await expect(page.getByRole('alert')).toContainText('The tutor stopped answering.');
  await expect(page.getByRole('button', { name: 'Send' })).toBeVisible();
});

test('explains when the tutor cannot be reached, and works once it can', async ({ page }) => {
  await page.route('**/api/v1/sessions', (route) => route.abort('connectionrefused'));
  await openTutor(page);

  await ask(page, 'What is a magnet?');

  await expect(page.getByRole('alert')).toContainText("The tutor isn't responding.");
  await expect(answer(page)).toContainText("This answer couldn't be finished.");

  await page.unroute('**/api/v1/sessions');
  await ask(page, 'What is a magnet?');
  await expect(answer(page)).toContainText(ANSWER_END);
  await expect(page.getByRole('alert')).toBeHidden();
});
