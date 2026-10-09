import { expect, test, type Page } from '@playwright/test';

// The sidebar lists the dummy chats in src/features/chat/mockChats.ts until tutor-api serves the
// chat history.
const COMPASS_CHAT = '5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e';
const COMPASS_TITLE = 'Why does a compass needle move near a wire?';
const PENCIL_TITLE = 'Why does a pencil look bent in water?';
const LONG_TITLE =
  'Who wrote the Indian constitution and what are the fundamental duties of every citizen';

const sidebar = (page: Page) => page.getByRole('navigation', { name: 'Recent chats' });
const chatRow = (page: Page, title: string) =>
  sidebar(page).getByRole('button', { name: title, exact: true });
const openChatRow = (page: Page) => sidebar(page).locator('[aria-current="page"]');
const answers = (page: Page) => page.getByRole('article', { name: 'Answer' });
const welcome = (page: Page) =>
  page.getByRole('heading', { name: 'What do you want to understand today?' });

test('opens on a new chat, with the recent chats and who is using the app', async ({ page }) => {
  await page.goto('/');

  await expect(page).toHaveURL(/#\/chat$/);
  await expect(welcome(page)).toBeVisible();
  await expect(chatRow(page, COMPASS_TITLE)).toBeVisible();
  await expect(chatRow(page, PENCIL_TITLE)).toBeVisible();
  await expect(openChatRow(page)).toHaveCount(0);
  await expect(page.getByRole('complementary').getByText('Bright Dolphin')).toBeVisible();
});

test('opens a chat from the sidebar, highlighted and at its own address', async ({ page }) => {
  await page.goto('/#/chat');

  await chatRow(page, COMPASS_TITLE).click();

  await expect(page).toHaveURL(new RegExp(`#/chat/${COMPASS_CHAT}$`));
  await expect(chatRow(page, COMPASS_TITLE)).toHaveAttribute('aria-current', 'page');
  await expect(answers(page)).toHaveCount(2);
  await expect(answers(page).first()).toContainText('A compass needle is a small magnet');
  await expect(answers(page).last()).toContainText('You stopped this answer.');

  // Another chat takes its place, and the highlight moves with it.
  await chatRow(page, PENCIL_TITLE).click();
  await expect(chatRow(page, PENCIL_TITLE)).toHaveAttribute('aria-current', 'page');
  await expect(chatRow(page, COMPASS_TITLE)).not.toHaveAttribute('aria-current', 'page');
  await expect(answers(page)).toHaveCount(1);
  await expect(answers(page).first()).toContainText('This bending is called refraction.');
});

test('keeps the open chat after a refresh', async ({ page }) => {
  await page.goto(`/#/chat/${COMPASS_CHAT}`);

  await page.reload();

  await expect(chatRow(page, COMPASS_TITLE)).toHaveAttribute('aria-current', 'page');
  await expect(answers(page)).toHaveCount(2);
});

test('New Chat leaves the open chat for an empty one', async ({ page }) => {
  await page.goto(`/#/chat/${COMPASS_CHAT}`);

  await page.getByRole('button', { name: 'New Chat', exact: true }).click();

  await expect(page).toHaveURL(/#\/chat$/);
  await expect(welcome(page)).toBeVisible();
  await expect(answers(page)).toHaveCount(0);
  await expect(openChatRow(page)).toHaveCount(0);
});

test('opens a new chat for an address it does not know', async ({ page }) => {
  for (const hash of ['#/somewhere', '#/chat/0123456789abcdef0123456789abcdef']) {
    await page.goto(`/${hash}`);
    await expect(page).toHaveURL(/#\/chat$/);
    await expect(welcome(page)).toBeVisible();
  }
});

test('a long title stays on one line and shows in full on hover', async ({ page }) => {
  await page.goto('/#/chat');

  const row = chatRow(page, LONG_TITLE);
  await expect(row).toHaveAttribute('title', LONG_TITLE);
  const { height } = (await row.boundingBox()) ?? { height: 0 };
  expect(height).toBe(40);
});
