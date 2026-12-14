// Screenshots the running UI with the installed Google Chrome, through the frontend's Playwright,
// so no browser download is needed. Prints the page title and any JavaScript errors.
// Usage: node screenshot.mjs OUT.png [URL]
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const repo = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..', '..');
const require = createRequire(join(repo, 'frontend', 'package.json'));
const { chromium } = require('@playwright/test');

const [out = '/tmp/ai-tutor.png', url = 'http://127.0.0.1:5173/'] = process.argv.slice(2);
const browser = await chromium.launch({ channel: 'chrome', headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto(url, { waitUntil: 'networkidle' });
  await page.screenshot({ path: out });
  console.log(`saved ${out} | title: ${await page.title()} | page errors: ${errors.length ? errors.join('; ') : 'none'}`);
} finally {
  await browser.close();
}
