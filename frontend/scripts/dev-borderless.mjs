import { spawn } from 'node:child_process';
import { existsSync, mkdirSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import process from 'node:process';

if (process.platform !== 'darwin') {
  console.error('The Borderless Chrome development command is available on macOS only.');
  process.exit(1);
}

const frontendDir = process.cwd();
const profileDir = join(
  homedir(),
  'Library',
  'Application Support',
  'Offline AI Tutor',
  'Chrome Profile',
);
const chromePath = [
  process.env.CHROME_BIN,
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  join(homedir(), 'Applications/Google Chrome.app/Contents/MacOS/Google Chrome'),
].find((path) => path && existsSync(path));
const children = new Set();
let requestedSignal;

if (!chromePath) {
  console.error('Google Chrome was not found. Set CHROME_BIN to its executable path.');
  process.exit(1);
}

function start(command, args, options = {}) {
  const child = spawn(command, args, {
    cwd: frontendDir,
    detached: true,
    stdio: 'inherit',
    ...options,
  });
  children.add(child);
  child.once('close', () => children.delete(child));
  child.once('error', (error) => {
    console.error(`Could not start ${command}:`, error);
  });
  return child;
}

function stop(child) {
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  try {
    process.kill(-child.pid, 'SIGTERM');
  } catch (error) {
    if (error.code !== 'ESRCH') throw error;
  }
}

function kill(child) {
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  try {
    process.kill(-child.pid, 'SIGKILL');
  } catch (error) {
    if (error.code !== 'ESRCH') throw error;
  }
}

function waitForClose(child) {
  if (child.exitCode !== null || child.signalCode !== null) {
    return Promise.resolve();
  }
  return new Promise((resolve) => child.once('close', resolve));
}

const signalReceived = new Promise((resolve) => {
  for (const signal of ['SIGINT', 'SIGTERM']) {
    process.once(signal, () => {
      requestedSignal = signal;
      for (const child of children) stop(child);
      resolve();
    });
  }
});

async function run(command, args, options = {}) {
  const child = start(command, args, options);
  const [code, signal] = await new Promise((resolve, reject) => {
    child.once('error', reject);
    child.once('close', (exitCode, exitSignal) => resolve([exitCode, exitSignal]));
  });
  if (code !== 0 && !requestedSignal) {
    throw new Error(`${command} exited ${signal ? `on ${signal}` : `with code ${code}`}.`);
  }
}

function waitForViteUrl(vite) {
  return new Promise((resolve, reject) => {
    let pending = '';
    let settled = false;
    const consume = (chunk) => {
      pending += chunk.toString();
      const lines = pending.split(/\r?\n/);
      pending = lines.pop() ?? '';
      for (const line of lines) {
        const ansiEscape = String.fromCharCode(27);
        const cleanLine = line.replace(new RegExp(`${ansiEscape}\\[[0-9;]*m`, 'g'), '');
        const match = cleanLine.match(/\bLocal:\s+(https?:\/\/\S+)/);
        if (match && !settled) {
          settled = true;
          resolve(match[1]);
        }
      }
    };
    vite.stdout.on('data', consume);
    vite.stderr.on('data', consume);
    vite.once('close', (code, signal) => {
      if (!settled) {
        reject(new Error(`Vite exited before becoming ready (${signal ?? code}).`));
      }
    });
  });
}

async function waitForReadyUrl(vite) {
  const url = await waitForViteUrl(vite);
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline) {
    if (vite.exitCode !== null || vite.signalCode !== null) {
      throw new Error('Vite exited before its development URL became ready.');
    }
    try {
      const response = await fetch(url);
      if (response.ok) return url;
    } catch {
      // Vite has printed its URL but may not yet accept requests.
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error(`Vite did not become ready at ${url} within 30 seconds.`);
}

async function main() {
  mkdirSync(profileDir, { recursive: true });
  await run('pnpm', ['gen:api']);
  if (requestedSignal) return;

  const vite = start('pnpm', ['exec', 'vite', ...process.argv.slice(2).filter((arg) => arg !== '--')], {
    stdio: ['inherit', 'pipe', 'pipe'],
  });
  vite.stdout.on('data', (chunk) => process.stdout.write(chunk));
  vite.stderr.on('data', (chunk) => process.stderr.write(chunk));
  const url = await waitForReadyUrl(vite);
  console.info(`Opening Borderless Chrome at ${url}`);

  const chrome = start(chromePath, [
    `--app=${url}`,
    `--user-data-dir=${profileDir}`,
    '--disable-extensions',
    '--no-first-run',
    '--no-default-browser-check',
  ], { stdio: 'ignore' });

  await Promise.race([waitForClose(vite), waitForClose(chrome), signalReceived]);
}

try {
  await main();
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
} finally {
  const runningChildren = [...children];
  for (const child of runningChildren) stop(child);
  await Promise.all(runningChildren.map(async (child) => {
    await Promise.race([
      waitForClose(child),
      new Promise((resolve) => setTimeout(resolve, 3000)),
    ]);
    if (child.exitCode === null && child.signalCode === null) kill(child);
    await waitForClose(child);
  }));
  if (requestedSignal === 'SIGINT') process.exitCode = 130;
  if (requestedSignal === 'SIGTERM') process.exitCode = 143;
}
