import { spawn } from 'node:child_process';
import { existsSync, mkdirSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import process from 'node:process';

const frontendDir = process.cwd();
const children = new Set();
const chromeProcessGroups = new Set();
let requestedSignal;

const isWindows = process.platform === 'win32';
const isMacOS = process.platform === 'darwin';

if (!isWindows && !isMacOS) {
  console.error(
    'Borderless Chrome development is supported on macOS and Windows only.',
  );
  process.exit(1);
}

const profileDir = isWindows
  ? join(
      process.env.LOCALAPPDATA ?? join(homedir(), 'AppData', 'Local'),
      'Offline AI Tutor',
      'Chrome Profile',
    )
  : join(
      homedir(),
      'Library',
      'Application Support',
      'Offline AI Tutor',
      'Chrome Profile',
    );

const chromePath = [
  process.env.CHROME_BIN,
  ...(isWindows
    ? [
        process.env.PROGRAMFILES
          ? join(
              process.env.PROGRAMFILES,
              'Google',
              'Chrome',
              'Application',
              'chrome.exe',
            )
          : null,
        process.env['PROGRAMFILES(X86)']
          ? join(
              process.env['PROGRAMFILES(X86)'],
              'Google',
              'Chrome',
              'Application',
              'chrome.exe',
            )
          : null,
        process.env.LOCALAPPDATA
          ? join(
              process.env.LOCALAPPDATA,
              'Google',
              'Chrome',
              'Application',
              'chrome.exe',
            )
          : null,
      ]
    : [
        '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
        join(
          homedir(),
          'Applications',
          'Google Chrome.app',
          'Contents',
          'MacOS',
          'Google Chrome',
        ),
      ]),
].find((path) => path && existsSync(path));

if (!chromePath) {
  console.error(
    'Google Chrome was not found. Set CHROME_BIN to its executable path.',
  );
  process.exit(1);
}

function getCommand(command) {
  return isWindows && command === 'pnpm' ? 'pnpm.cmd' : command;
}

// function start(command, args, options = {}) {
//   const child = spawn(getCommand(command), args, {
//     cwd: frontendDir,
//     detached: !isWindows,
//     stdio: 'inherit',
//     ...options,
//   });

function start(command, args, options = {}) {
  const child = spawn(getCommand(command), args, {
    cwd: frontendDir,
    detached: !isWindows,
    stdio: 'inherit',
    shell: isWindows && command === 'pnpm',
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
  if (!child || child.exitCode !== null || child.signalCode !== null) {
    return;
  }

  try {
    if (isWindows) {
      spawn(
        'taskkill.exe',
        ['/pid', String(child.pid), '/T', '/F'],
        { stdio: 'ignore' },
      );
    } else {
      process.kill(-child.pid, 'SIGTERM');
    }
  } catch (error) {
    if (error.code !== 'ESRCH') {
      throw error;
    }
  }
}

function signalProcessGroup(processGroupId, signal) {
  try {
    process.kill(-processGroupId, signal);
  } catch (error) {
    if (error.code !== 'ESRCH') throw error;
  }
}

async function waitForProcessGroupClose(processGroupId, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      process.kill(-processGroupId, 0);
    } catch (error) {
      if (error.code === 'ESRCH') return;
      if (error.code !== 'EPERM') throw error;
    }
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
}

function kill(child) {
  if (!child || child.exitCode !== null || child.signalCode !== null) {
    return;
  }

  try {
    if (isWindows) {
      spawn(
        'taskkill.exe',
        ['/pid', String(child.pid), '/T', '/F'],
        { stdio: 'ignore' },
      );
    } else {
      process.kill(-child.pid, 'SIGKILL');
    }
  } catch (error) {
    if (error.code !== 'ESRCH') {
      throw error;
    }
  }
}

function waitForClose(child) {
  if (child.exitCode !== null || child.signalCode !== null) {
    return Promise.resolve();
  }

  return new Promise((resolve) => child.once('close', resolve));
}

const signalHandlers = new Map();
const signalReceived = new Promise((resolve) => {
  for (const signal of ['SIGINT', 'SIGTERM']) {
    const handler = () => {
      requestedSignal = signal;

      for (const child of children) {
        stop(child);
      }

      for (const processGroupId of chromeProcessGroups) {
        signalProcessGroup(processGroupId, 'SIGTERM');
      }

      resolve();
    };
    signalHandlers.set(signal, handler);
    process.once(signal, handler);
  }
});

async function run(command, args, options = {}) {
  const child = start(command, args, options);

  const [code, signal] = await new Promise((resolve, reject) => {
    child.once('error', reject);

    child.once('close', (exitCode, exitSignal) => {
      resolve([exitCode, exitSignal]);
    });
  });

  if (code !== 0 && !requestedSignal) {
    throw new Error(
      `${command} exited ${
        signal ? `on ${signal}` : `with code ${code}`
      }.`,
    );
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

        const cleanLine = line.replace(
          new RegExp(`${ansiEscape}\\[[0-9;]*m`, 'g'),
          '',
        );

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
        reject(
          new Error(
            `Vite exited before becoming ready (${signal ?? code}).`,
          ),
        );
      }
    });
  });
}

async function waitForReadyUrl(vite) {
  const url = await waitForViteUrl(vite);
  const deadline = Date.now() + 30000;

  while (Date.now() < deadline) {
    if (vite.exitCode !== null || vite.signalCode !== null) {
      throw new Error(
        'Vite exited before its development URL became ready.',
      );
    }

    try {
      const response = await fetch(url);

      if (response.ok) {
        return url;
      }
    } catch {
      // Vite has printed its URL but may not yet accept requests.
    }

    await new Promise((resolve) => setTimeout(resolve, 100));
  }

  throw new Error(
    `Vite did not become ready at ${url} within 30 seconds.`,
  );
}

async function main() {
  mkdirSync(profileDir, { recursive: true });

  await run('pnpm', ['gen:api']);

  if (requestedSignal) {
    return;
  }

  const vite = start(
    'pnpm',
    [
      'exec',
      'vite',
      ...process.argv.slice(2).filter((arg) => arg !== '--'),
    ],
    {
      stdio: ['inherit', 'pipe', 'pipe'],
    },
  );

  vite.stdout.on('data', (chunk) => process.stdout.write(chunk));
  vite.stderr.on('data', (chunk) => process.stderr.write(chunk));

  const url = await waitForReadyUrl(vite);

  console.info(`Opening Borderless Chrome at ${url}`);

  const chrome = start(
    chromePath,
    [
      `--app=${url}`,
      `--user-data-dir=${profileDir}`,
      '--disable-extensions',
      '--no-first-run',
      '--no-default-browser-check',
    ],
    {
      stdio: 'ignore',
    },
  );
  if (chrome.pid) chromeProcessGroups.add(chrome.pid);

  // Chrome can hand the app window to an existing browser process and exit;
  // Vite or an explicit shutdown signal controls the lifetime of this session.
  await Promise.race([waitForClose(vite), signalReceived]);
}

try {
  await main();
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
} finally {
  for (const [signal, handler] of signalHandlers) {
    process.removeListener(signal, handler);
  }
  const runningChildren = [...children];

  for (const child of runningChildren) {
    stop(child);
  }

  for (const processGroupId of chromeProcessGroups) {
    signalProcessGroup(processGroupId, 'SIGTERM');
  }

  await Promise.all(
    runningChildren.map(async (child) => {
      await Promise.race([
        waitForClose(child),
        new Promise((resolve) => setTimeout(resolve, 3000)),
      ]);

      if (child.exitCode === null && child.signalCode === null) {
        kill(child);
      }

      await waitForClose(child);
    }),
  );

  await Promise.all([...chromeProcessGroups].map(async (processGroupId) => {
    await waitForProcessGroupClose(processGroupId, 3000);
    signalProcessGroup(processGroupId, 'SIGKILL');
    await waitForProcessGroupClose(processGroupId, 1000);
  }));
  chromeProcessGroups.clear();

  if (requestedSignal === 'SIGINT') {
    process.exitCode = 130;
  }

  if (requestedSignal === 'SIGTERM') {
    process.exitCode = 143;
  }
}
