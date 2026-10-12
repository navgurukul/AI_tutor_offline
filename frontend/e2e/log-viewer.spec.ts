import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { expect, test, type Page } from '@playwright/test';

// The viewer is opened from disk, as it is after a build: the deployed web folder or a checkout.
const VIEWER = new URL('../public/log-viewer.html', import.meta.url).href;

const SESSION = '83203360d7694ce3af6c1aefb46dc442';
const WARM = '9a1e4c2b7d3f4a1b8c9d0e1f2a3b4c5d';
const COLD = '5be1f00d1234567890abcdef12345678';
const FAILED = 'c0ffee00aaaabbbbccccddddeeeeffff';

// turns-backend.csv's columns, in the turn log's order (backend/src/ai_tutor/api/telemetry/turns.py).
const COLUMNS = [
  'ts_utc', 'turn_id', 'session_id', 'question_chars', 'history_msgs', 'retrieval_ms', 'sources',
  'context_chars', 'prompt_tokens', 'prefill_ms', 'ttft_ms', 'completion_tokens', 'generation_ms',
  'tokens_per_second', 'load_ms', 'total_ms', 'answer_chars', 'profile', 'chat_model', 'status',
  'finish_reason', 'error_code', 'last_stage', 'accept_ms', 'passages_read', 'prompt_chars',
  'max_gap_ms', 'idle_s', 'power', 'free_ram_mb', 'template_set', 'profile_hash', 'app_version',
  'run_label',
];

const RUN = {
  session_id: SESSION, history_msgs: 0, profile: 'dev', chat_model: 'ollama:qwen3.5:2b-q4_K_M',
  template_set: 'poc-v1', profile_hash: '52d66e015d52', app_version: '0.1.0+abc1234', run_label: '',
};

const TURNS: Record<string, unknown>[] = [
  {
    ...RUN, ts_utc: '2026-10-09T05:45:20Z', turn_id: WARM, question_chars: 16, retrieval_ms: 64,
    sources: 2, context_chars: 638, prompt_tokens: 279, prefill_ms: 1880, ttft_ms: 2007,
    completion_tokens: 133, generation_ms: 7452, tokens_per_second: 17.8, load_ms: 4,
    total_ms: 9459, answer_chars: 701, status: 'completed', finish_reason: 'stop',
    last_stage: 'done', accept_ms: 7, passages_read: 1, prompt_chars: 1234, max_gap_ms: 110,
  },
  {
    ...RUN, ts_utc: '2026-10-09T05:46:44Z', turn_id: COLD, question_chars: 42, retrieval_ms: 70,
    sources: 2, context_chars: 900, prompt_tokens: 320, prefill_ms: 1750, ttft_ms: 5100,
    completion_tokens: 140, generation_ms: 7800, tokens_per_second: 17.9, load_ms: 3200,
    total_ms: 13000, answer_chars: 640, status: 'completed', finish_reason: 'stop',
    last_stage: 'done', accept_ms: 9, passages_read: 2, prompt_chars: 1500, max_gap_ms: 90,
    idle_s: 23.9,
  },
  {
    ...RUN, ts_utc: '2026-10-09T05:47:30Z', turn_id: FAILED, question_chars: 20, retrieval_ms: 66,
    sources: 1, status: 'failed', error_code: 'MODEL_UNAVAILABLE', last_stage: 'retrieved',
    accept_ms: 8, passages_read: 1, idle_s: 30.2,
  },
];

function csv(columns: string[], rows: Record<string, unknown>[]): string {
  const cell = (v: unknown) => (v == null ? '' : String(v));
  return '\ufeff' + [columns, ...rows.map((r) => columns.map((c) => cell(r[c])))].map((r) => r.join(',')).join('\r\n') + '\r\n';
}

function line(ts: string, level: string, logger: string, msg: string, fields: Record<string, unknown> = {}): string {
  return JSON.stringify({ ts, level, logger, msg, ...fields });
}

function turnLine(turn: Record<string, unknown>, ts: string, requestId: string): string {
  const { ts_utc: _, ...fields } = turn;
  return line(ts, 'INFO', 'ai_tutor.api.telemetry.turns', `turn ${turn.status}`, {
    event: 'turn.completed', request_id: requestId, ...fields,
  });
}

/** A logs folder: name → content. */
function logFiles(): Record<string, string> {
  const files: Record<string, string> = {};
  files['backend.log'] = [
    line('2026-10-09T05:43:01.171Z', 'INFO', 'ai_tutor.api.main', 'tutor-api 0.1.0+abc1234 started (profile dev)', {
      event: 'app.started', app_version: '0.1.0+abc1234', profile: 'dev', profile_hash: '52d66e015d52',
      packaged: false, run_label: '', python: '3.12.10', os: 'Windows-11', cpu: 'Intel64', logical_cpus: 8,
      ram_total_mb: 7900, ram_free_mb: 3100, log_dir: 'C:\\ProgramData\\AITutor\\logs',
    }),
    line('2026-10-09T05:43:01.355Z', 'INFO', 'uvicorn.error', 'Application startup complete.'),
    line('2026-10-09T05:43:07.320Z', 'INFO', 'ai_tutor.api.main', 'model loaded', {
      event: 'model.warmed', chat_model: 'ollama:qwen3.5:2b-q4_K_M', warm_ms: 5980,
    }),
    turnLine(TURNS[0], '2026-10-09T05:45:20.683Z', 'r-warm-0001'),
    line('2026-10-09T05:45:20.686Z', 'INFO', 'ai_tutor.api.middleware.request_id', 'POST /api/v1/sessions/{session_id}/turns 200 in 9470 ms', {
      event: 'http.request', request_id: 'r-warm-0001', session_id: SESSION, turn_id: WARM, status: 200,
    }),
    turnLine(TURNS[1], '2026-10-09T05:46:44.100Z', 'r-cold-0002'),
    line('2026-10-09T05:47:30.000Z', 'WARNING', 'ai_tutor.llm.providers.ollama.chat', 'Ollama is not reachable at http://127.0.0.1:11435', {
      turn_id: FAILED, request_id: 'r-fail-0003',
    }),
    turnLine(TURNS[2], '2026-10-09T05:47:30.010Z', 'r-fail-0003'),
    line('2026-10-09T05:48:00.000Z', 'ERROR', 'ai_tutor.api.errors', 'INTERNAL: unexpected error', {
      request_id: 'r-boom-0004', exc: 'Traceback (most recent call last):\nValueError: boom',
    }),
    'Not JSON: a line some other writer left behind',
  ].join('\n') + '\n';

  files['turns-backend.csv'] = csv(COLUMNS, TURNS);
  files['turns-frontend.csv'] = csv(
    ['ts_utc', 'turn_id', 'session_id', 'ttft_ms', 'first_sentence_ms', 'first_audio_ms', 'full_reply_ms', 'fully_spoken_ms', 'answer_chars', 'input_mode', 'stt_final_ms', 'status'],
    [{ ts_utc: '2026-10-09T05:45:21Z', turn_id: WARM, session_id: SESSION, ttft_ms: 2150, full_reply_ms: 9600, answer_chars: 701, input_mode: 'text', status: 'completed' }],
  );
  files['prompts.jsonl'] = JSON.stringify({
    ts: '2026-10-09T05:45:20.684675Z', turn_id: WARM, session_id: SESSION, chat_model: 'ollama:qwen3.5:2b-q4_K_M',
    template_set: 'poc-v1', status: 'completed', temperature: 0.3, max_tokens: 400,
    messages: [{ role: 'system', content: 'Patient tutor for a Class 9 student.' }, { role: 'user', content: 'What is inertia?' }],
    answer: 'Inertia is the tendency of an object to keep doing what it is doing.',
  }) + '\n';
  files['ollama.log'] = 'time=2026-10-09T11:13:01 level=INFO msg="llama runner started in 5.98 seconds"\n';
  files['notes.md'] = 'not a log';
  return files;
}

/** A support bundle as unzipped: the logs one folder down, next to a folder it must not read. */
function writeBundle(root: string): string {
  const logs = path.join(root, 'bundle', 'logs');
  mkdirSync(logs, { recursive: true });
  mkdirSync(path.join(root, 'bundle', 'config'), { recursive: true });
  writeFileSync(path.join(root, 'bundle', 'config', 'device.json'), '{}');
  for (const [name, text] of Object.entries(logFiles())) writeFileSync(path.join(logs, name), text);
  return path.join(root, 'bundle');
}

async function openBundle(page: Page, root: string) {
  await page.goto(VIEWER);
  await expect(page.getByRole('heading', { name: 'See what the tutor did, and how long it took' })).toBeVisible();
  // The folder input stands in for the browser's folder picker, which a test cannot drive.
  await page.locator('#pick-dir').setInputFiles(writeBundle(root));
  await expect(page.locator('#source-name')).toHaveText('bundle/logs');
}

const tab = (page: Page, name: RegExp) => page.getByRole('tab', { name });

test('reports the evaluation numbers by the report rules, from a parent folder', async ({ page }, info) => {
  const requests: string[] = [];
  page.on('request', (request) => requests.push(request.url()));
  await openBundle(page, info.outputPath());

  // Completed, grounded and warm turns only: the cold turn is left out until asked for.
  const firstWord = page.locator('.tile').filter({ hasText: 'ttft_ms' }).first();
  await expect(firstWord.locator('.tile-value')).toContainText('2.01 s');
  await expect(firstWord).toContainText('n 1');
  await expect(page.locator('.counts')).toContainText('3 turns: 2 completed, 0 cancelled (0 %), 1 failed (33 %)');
  await expect(page.locator('.counts')).toContainText('left out: 1 cold');

  await page.getByLabel('Warm turns only').uncheck();
  await expect(firstWord).toContainText('n 2');

  // The UI's own clock, joined on turn_id.
  await expect(page.locator('.tile').filter({ hasText: 'First word on screen' })).toContainText('2.15 s');
  await expect(page.getByText('1 error and 1 warning')).toBeVisible();
  await expect(page.locator('dl.facts')).toContainText('Development');
  await expect(page.locator('dl.facts')).toContainText('ollama:qwen3.5:2b-q4_K_M loaded in 5.98 s');

  // Nothing but the page itself and the files it was given.
  expect(requests.every((url) => url.startsWith('file:') || url.startsWith('data:'))).toBe(true);
});

test('explains one turn and links to its log lines and prompt', async ({ page }, info) => {
  await openBundle(page, info.outputPath());
  await tab(page, /^Turns/).click();
  await expect(page.locator('.bar-row')).toHaveCount(3);

  await page.locator('#turns-q').fill(COLD.slice(0, 8));
  await page.locator('#turns-body table button').click();
  const details = page.getByRole('dialog');
  await expect(details).toContainText('The model was loaded for this turn (3.20 s)');
  await expect(details).toContainText('Before the first word (5.10 s), most of the time went to model load');
  await details.getByRole('button', { name: 'Close' }).click();

  await page.locator('#turns-q').fill(WARM.slice(0, 8));
  await page.locator('#turns-body table button').click();
  await expect(details).toContainText("The UI's timings");
  await details.getByRole('button', { name: 'Show its log lines' }).click();
  await expect(tab(page, /^Log events/)).toHaveAttribute('aria-selected', 'true');
  await expect(page.locator('.chip')).toContainText(`Only turn ${WARM.slice(0, 8)}`);
  await expect(page.locator('.ev')).toHaveCount(2);

  await tab(page, /^Turns/).click();
  await page.locator('#turns-body table button').click();
  await details.getByRole('button', { name: 'Show the prompt and answer' }).click();
  await expect(page.locator('#prompts-body')).toContainText('What is inertia?');
  await expect(page.locator('#prompts-body')).toContainText('Inertia is the tendency of an object');
});

test('filters the event log and shows a stack trace', async ({ page }, info) => {
  await openBundle(page, info.outputPath());
  await tab(page, /^Log events/).click();
  await page.locator('#ev-level').selectOption('warning');
  await expect(page.locator('.ev')).toHaveCount(2);
  await page.locator('.ev', { hasText: 'INTERNAL: unexpected error' }).locator('summary').click();
  await expect(page.locator('.ev pre.exc')).toContainText('ValueError: boom');

  await page.locator('#ev-level').selectOption('');
  await page.locator('#ev-event').selectOption('turn.completed');
  await expect(page.locator('.ev')).toHaveCount(3);
});

test('opens the default logs at once when the log server serves the page', async ({ page }) => {
  // Stands in for ai_tutor.api.telemetry.viewer, whose own tests cover what it serves.
  const files = logFiles();
  await page.route(/\/logs\//, (route) => {
    const name = decodeURIComponent(new URL(route.request().url()).pathname.split('/logs/')[1]);
    if (name === 'index.json') {
      const listed = Object.entries(files).map(([n, text]) => ({ name: n, size: text.length, modified: 1760000000000 }));
      return route.fulfill({ json: { path: 'C:\\ProgramData\\AITutor\\logs', exists: true, files: listed } });
    }
    return name in files ? route.fulfill({ body: files[name], contentType: 'text/plain' }) : route.fulfill({ status: 404 });
  });
  await page.goto('/log-viewer.html');

  await expect(page.locator('#source-name')).toHaveText('C:\\ProgramData\\AITutor\\logs');
  await expect(tab(page, /^Turns/)).toHaveText('Turns 3');
  await expect(page.getByLabel('Follow live')).toBeChecked();
  await expect(page.getByRole('heading', { name: 'See what the tutor did, and how long it took' })).toBeHidden();
});

test('follows a chosen folder as turns are written, and opens it again next time', async ({ page }) => {
  // Served by the dev server: the browser's own private file system, which stands in for the
  // folder picker here, needs an http origin.
  await page.goto('/log-viewer.html');
  await page.evaluate(async (files) => {
    const root = await navigator.storage.getDirectory();
    const app = await root.getDirectoryHandle('AITutor', { create: true });
    await (await app.getDirectoryHandle('state', { create: true })).getFileHandle('state.db', { create: true });
    const logs = await app.getDirectoryHandle('logs', { create: true });
    const write = async (name: string, text: string) => {
      const writable = await (await logs.getFileHandle(name, { create: true })).createWritable();
      await writable.write(text);
      await writable.close();
    };
    await write('turns-backend.csv', files.oneTurn);
    Object.assign(window, { showDirectoryPicker: async () => app, writeLog: write });
  }, { oneTurn: csv(COLUMNS, TURNS.slice(0, 1)) });

  await page.getByRole('button', { name: 'Choose logs folder' }).click();
  await expect(page.locator('#source-name')).toHaveText('AITutor/logs');
  await expect(tab(page, /^Turns/)).toHaveText('Turns 1');

  await page.getByLabel('Follow live').check();
  await page.evaluate((text) => (window as unknown as { writeLog: (n: string, t: string) => Promise<void> }).writeLog('turns-backend.csv', text), csv(COLUMNS, TURNS.slice(0, 2)));
  await expect(tab(page, /^Turns/)).toHaveText('Turns 2', { timeout: 10_000 });

  // The browser still lets the page read the folder (always so for its private file system), so
  // it opens by itself.
  await page.reload();
  await expect(page.locator('#source-name')).toHaveText('AITutor/logs');
  await expect(tab(page, /^Turns/)).toHaveText('Turns 2');

  // Once the browser would ask again, it takes one click.
  await page.addInitScript(() => {
    (FileSystemHandle.prototype as unknown as { queryPermission: () => Promise<string> }).queryPermission = async () => 'prompt';
  });
  await page.reload();
  await expect(page.getByRole('button', { name: 'Open AITutor again' })).toBeVisible();
});

test('lists the files, reads only known ones and shows any as text', async ({ page }, info) => {
  await openBundle(page, info.outputPath());
  await tab(page, /^Files/).click();
  const files = page.locator('#files-body table');
  await expect(files.getByRole('row', { name: /notes\.md/ })).toContainText('Not read');
  await expect(files.getByRole('row', { name: /backend\.log/ })).toContainText('10 lines, 1 line not JSON');
  await files.getByRole('row', { name: /ollama\.log/ }).getByRole('button', { name: 'View' }).click();
  await expect(page.locator('pre.raw')).toContainText('llama runner started');
});
