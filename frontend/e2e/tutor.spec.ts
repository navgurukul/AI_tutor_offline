import { expect, test, type Page } from '@playwright/test';

// The fake model's scripted reply (backend/profiles/test.toml).
const ANSWER_START = "This is the test tutor's answer.";
const ANSWER_END = 'to see it again.';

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

test('asks a question by text and streams the answer with its textbook source', async ({ page }) => {
  await openTutor(page);
  await expect(page.getByText('Class 9 Science').first()).toBeVisible();

  await ask(page, 'What is inertia?');

  await expect(page.getByText('What is inertia?')).toBeVisible();
  // Mid-answer: the first words are on screen and the answer can be stopped.
  await expect(answer(page)).toContainText(ANSWER_START);
  await expect(page.getByRole('button', { name: 'Stop' })).toBeVisible();
  // Finished: the whole answer, where to read more, and the box ready for the next question.
  await expect(answer(page)).toContainText(ANSWER_END);
  await expect(answer(page)).toContainText('From your textbook');
  await expect(answer(page)).toContainText('Science, Class 9');
  await expect(page.getByRole('button', { name: 'Send' })).toBeVisible();
  await expect(questionBox(page)).toBeFocused();
});

test('stops an answer midway', async ({ page }) => {
  await openTutor(page);
  await ask(page, 'What is inertia?');
  await expect(answer(page)).toContainText(ANSWER_START);

  await page.getByRole('button', { name: 'Stop' }).click();

  await expect(answer(page)).toContainText('You stopped this answer.');
  const stoppedAt = await answer(page).textContent();
  await page.waitForTimeout(2_000); // longer than the fake model takes to finish its reply
  await expect(answer(page)).toHaveText(stoppedAt ?? '');
  await expect(answer(page)).not.toContainText(ANSWER_END);
  await expect(page.getByRole('button', { name: 'Send' })).toBeVisible();
});

test('asks follow-up questions in the same session', async ({ page }) => {
  const sessions = countSessions(page);
  await openTutor(page);
  expect(sessions.count).toBe(0); // nothing is created until the first question

  await ask(page, 'What is inertia?');
  await expect(answer(page)).toContainText(ANSWER_END);
  await ask(page, 'How is it related to mass?');

  await expect(page.getByRole('article', { name: 'Answer' })).toHaveCount(2);
  await expect(answer(page)).toContainText(ANSWER_END);
  expect(sessions.count).toBe(1);
});

test('starts a new chat in a new session', async ({ page }) => {
  const sessions = countSessions(page);
  await openTutor(page);
  await ask(page, 'What is inertia?');
  await expect(answer(page)).toContainText(ANSWER_END);

  await page.getByRole('button', { name: 'New chat' }).click();

  await expect(page.getByRole('heading', { name: 'What would you like to learn?' })).toBeVisible();
  await expect(page.getByRole('article', { name: 'Answer' })).toHaveCount(0);
  await ask(page, 'What is mass?');
  await expect(answer(page)).toContainText(ANSWER_END);
  expect(sessions.count).toBe(2);
});

test('carries on in a new session when the backend has forgotten the old one', async ({ page }) => {
  const sessions = countSessions(page);
  await openTutor(page);
  await ask(page, 'What is inertia?');
  await expect(answer(page)).toContainText(ANSWER_END);

  // As after a backend restart: the session the page holds is gone.
  await page.route(
    '**/api/v1/sessions/*/turns',
    (route) =>
      route.fulfill({
        status: 404,
        contentType: 'application/problem+json',
        body: JSON.stringify({
          type: 'urn:ai-tutor:error:session-not-found',
          title: 'Session not found',
          status: 404,
          code: 'SESSION_NOT_FOUND',
          detail: 'This conversation has ended.',
          hint: 'Start a new chat to keep going.',
        }),
      }),
    { times: 1 },
  );
  await ask(page, 'What is mass?');

  await expect(page.getByRole('article', { name: 'Answer' })).toHaveCount(2);
  await expect(answer(page)).toContainText(ANSWER_END);
  await expect(page.getByRole('alert')).toBeHidden();
  expect(sessions.count).toBe(2);
});

test('says so when the textbooks have nothing on the question', async ({ page }) => {
  await page.route('**/api/v1/sessions/*/turns', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'text/event-stream',
      body:
        sseEvent(1, 'retrieval.completed', {
          sources: [],
          context_chars: 0,
          retrieval_ms: 0,
          follow_up: false,
        }) +
        sseEvent(2, 'answer.delta', { text: 'That is not in your book.' }) +
        sseEvent(3, 'answer.completed', {
          turn_id: '9a1e7c3b5d2f4a6e8c0b1d3f5a7e9c2b',
          answer: 'That is not in your book.',
          finish_reason: 'stop',
          usage: {},
          timings: {},
        }),
    }),
  );
  await openTutor(page);

  await ask(page, 'Explain photosynthesis');

  await expect(answer(page)).toContainText("I couldn't find this in your textbooks.");
  await expect(answer(page)).not.toContainText('From your textbook');
});

test('says what went wrong when the model is unavailable', async ({ page }) => {
  await page.route('**/api/v1/sessions/*/turns', (route) =>
    route.fulfill({
      status: 503,
      contentType: 'application/problem+json',
      body: JSON.stringify({
        type: 'urn:ai-tutor:error:llm-unavailable',
        title: 'The AI model is not available',
        status: 503,
        code: 'LLM_UNAVAILABLE',
        detail: "The tutor's AI model isn't running.",
        hint: 'Close the tutor and open it again.',
      }),
    }),
  );
  await openTutor(page);

  await ask(page, 'What is inertia?');

  const banner = page.getByRole('alert');
  await expect(banner).toContainText("The tutor's AI model isn't running.");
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
        sseEvent(1, 'answer.delta', { text: 'Inertia is' }) +
        sseEvent(2, 'error', {
          type: 'urn:ai-tutor:error:llm-timeout',
          title: 'The AI model stopped responding',
          status: 504,
          code: 'LLM_TIMEOUT',
          detail: "The tutor's AI model stopped responding.",
          hint: 'Please ask again.',
        }),
    }),
  );
  await openTutor(page);

  await ask(page, 'What is inertia?');

  await expect(answer(page)).toContainText('Inertia is');
  await expect(answer(page)).toContainText("This answer couldn't be finished.");
  await expect(page.getByRole('alert')).toContainText("The tutor's AI model stopped responding.");
  await expect(page.getByRole('button', { name: 'Send' })).toBeVisible();
});

test('explains when the tutor cannot be reached, and works once it can', async ({ page }) => {
  await page.route('**/api/v1/sessions', (route) => route.abort('connectionrefused'));
  await openTutor(page);

  await ask(page, 'What is inertia?');

  await expect(page.getByRole('alert')).toContainText("The tutor isn't responding.");
  await expect(answer(page)).toContainText("This answer couldn't be finished.");

  await page.unroute('**/api/v1/sessions');
  await ask(page, 'What is inertia?');
  await expect(answer(page)).toContainText(ANSWER_END);
  await expect(page.getByRole('alert')).toBeHidden();
});
