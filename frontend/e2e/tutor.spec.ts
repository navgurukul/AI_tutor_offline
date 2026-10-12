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

async function installFakeSpeechApi(page: Page, holdSocketOpen = false) {
  await page.addInitScript((shouldHoldSocketOpen) => {
    const testWindow = window as unknown as {
      speechSocket?: EventTarget & { readyState: number; sent: string[]; send: (data: string) => void; close: () => void };
      speechTrackStops: number;
      speechAudioContextCloses: number;
      speechSocketCloses: number;
      speechSocketCount: number;
      holdSpeechSocketOpen: boolean;
      emitSpeechMessage: (message: unknown) => void;
      disconnectSpeech: () => void;
    };
    testWindow.speechTrackStops = 0;
    testWindow.speechAudioContextCloses = 0;
    testWindow.speechSocketCloses = 0;
    testWindow.speechSocketCount = 0;
    testWindow.holdSpeechSocketOpen = shouldHoldSocketOpen;
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: async () => {
          const track = {
            readyState: 'live',
            stop: () => { testWindow.speechTrackStops += 1; },
            getSettings: () => ({}),
            addEventListener: () => undefined,
          };
          return { getTracks: () => [track], getAudioTracks: () => [track] };
        },
      },
    });
    class FakeAudioContext extends EventTarget {
      state = 'running';
      sampleRate = 48000;
      destination = {};
      audioWorklet = { addModule: async () => undefined };
      resume = async () => undefined;
      close = async () => { this.state = 'closed'; testWindow.speechAudioContextCloses += 1; };
      createMediaStreamSource() { return { connect: () => undefined, disconnect: () => undefined }; }
    }
    class FakeAudioWorkletNode {
      port = { onmessage: null as ((event: MessageEvent) => void) | null };
      connect() { return undefined; }
      disconnect() { return undefined; }
    }
    class FakeWebSocket extends EventTarget {
      static CONNECTING = 0;
      static OPEN = 1;
      static CLOSING = 2;
      static CLOSED = 3;
      readyState = FakeWebSocket.CONNECTING;
      binaryType = 'blob';
      bufferedAmount = 0;
      sent: string[] = [];
      constructor(url: string) {
        super();
        if (url.includes('/api/v1/speech/stt/stream')) testWindow.speechSocketCount += 1;
        testWindow.speechSocket = this;
        if (!testWindow.holdSpeechSocketOpen) {
          window.setTimeout(() => {
            this.readyState = FakeWebSocket.OPEN;
            this.dispatchEvent(new Event('open'));
          }, 0);
        }
      }
      send(data: string) {
        this.sent.push(data);
        if (JSON.parse(data).type === 'start') {
          this.dispatchEvent(new MessageEvent('message', { data: JSON.stringify({ type: 'ready', model: 'fake', sample_rate: 16000 }) }));
        }
      }
      close() {
        testWindow.speechSocketCloses += 1;
        this.readyState = FakeWebSocket.CLOSED;
        this.dispatchEvent(new CloseEvent('close', { code: 1000, wasClean: true }));
      }
    }
    Object.defineProperty(window, 'AudioContext', { configurable: true, value: FakeAudioContext });
    Object.defineProperty(window, 'AudioWorkletNode', { configurable: true, value: FakeAudioWorkletNode });
    Object.defineProperty(window, 'WebSocket', { configurable: true, value: FakeWebSocket });
    testWindow.emitSpeechMessage = (message) => testWindow.speechSocket?.dispatchEvent(new MessageEvent('message', { data: JSON.stringify(message) }));
    testWindow.disconnectSpeech = () => testWindow.speechSocket?.close();
  }, holdSocketOpen);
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

test('releases a late microphone grant after the composer unmounts during startup', async ({ page }) => {
  await page.addInitScript(() => {
    const testWindow = window as unknown as {
      resolveMicrophone?: (stream: MediaStream) => void;
      microphoneStopCount: number;
    };
    testWindow.microphoneStopCount = 0;
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: () =>
          new Promise<MediaStream>((resolve) => {
            testWindow.resolveMicrophone = resolve;
          }),
      },
    });
  });
  await openTutor(page);
  await page.getByRole('button', { name: 'Speak' }).click();
  await expect(page.getByRole('button', { name: 'Starting…' })).toBeVisible();

  await page.getByRole('button', { name: 'New chat' }).click();
  await expect(page.getByRole('heading', { name: 'What would you like to learn?' })).toBeVisible();
  await page.evaluate(() => {
    const testWindow = window as unknown as {
      resolveMicrophone?: (stream: MediaStream) => void;
      microphoneStopCount: number;
    };
    const track = { stop: () => { testWindow.microphoneStopCount += 1; } };
    testWindow.resolveMicrophone?.({
      getTracks: () => [track],
    } as unknown as MediaStream);
  });

  await expect.poll(() =>
    page.evaluate(
      () => (window as unknown as { microphoneStopCount: number }).microphoneStopCount,
    ),
  ).toBe(1);
});

test('unmount during socket startup closes the acquired microphone and audio resources', async ({ page }) => {
  await installFakeSpeechApi(page, true);
  await openTutor(page);
  await page.getByRole('button', { name: 'Speak' }).click();
  await expect(page.getByRole('button', { name: 'Starting…' })).toBeVisible();
  await page.getByRole('button', { name: 'New chat' }).click();
  await expect(page.getByRole('heading', { name: 'What would you like to learn?' })).toBeVisible();
  await expect.poll(() => page.evaluate(() => {
    const testWindow = window as unknown as { speechTrackStops: number; speechAudioContextCloses: number; speechSocketCloses: number };
    return [testWindow.speechTrackStops, testWindow.speechAudioContextCloses, testWindow.speechSocketCloses];
  })).toEqual([1, 1, 1]);
});

test('transcribes editable text, stops the stream, and cleans up on final', async ({ page }) => {
  await installFakeSpeechApi(page);
  await openTutor(page);
  await page.getByRole('button', { name: 'Speak' }).click();
  await expect(page.getByRole('button', { name: 'Stop recording' })).toBeVisible();
  await expect.poll(() => page.evaluate(() => (window as unknown as { speechSocketCount: number }).speechSocketCount)).toBe(1);
  for (const transcript of ['hello everyone', 'I am learning Python']) {
    await page.evaluate((text) => (window as unknown as { emitSpeechMessage: (message: unknown) => void })
      .emitSpeechMessage({ type: 'partial', text }), transcript);
    await expect(questionBox(page)).toHaveValue(transcript);
  }
  await expect(questionBox(page)).toHaveCSS('text-transform', 'none');
  await questionBox(page).fill('edited words');
  await page.getByRole('button', { name: 'Stop recording' }).click();
  await expect.poll(() => page.evaluate(() => JSON.parse((window as unknown as { speechSocket: { sent: string[] } }).speechSocket.sent.at(-1) ?? '{}').type))
    .toBe('stop');
  await page.evaluate(() => (window as unknown as { emitSpeechMessage: (message: unknown) => void })
    .emitSpeechMessage({ type: 'final', text: 'today we are learning about AI', reason: 'stop', duration_ms: 800, decode_ms: 20 }));
  await expect(questionBox(page)).toHaveValue('today we are learning about AI');
  await expect(page.getByRole('button', { name: 'Speak' })).toBeVisible();
  await expect.poll(() => page.evaluate(() => (window as unknown as { speechTrackStops: number }).speechTrackStops)).toBe(1);
});

test('shows STT server errors and disconnects and releases microphone tracks', async ({ page }) => {
  await installFakeSpeechApi(page);
  await openTutor(page);
  await page.getByRole('button', { name: 'Speak' }).click();
  await expect(page.getByRole('button', { name: 'Stop recording' })).toBeVisible();
  await page.evaluate(() => (window as unknown as { emitSpeechMessage: (message: unknown) => void })
    .emitSpeechMessage({ type: 'error', code: 'STT_IDLE_TIMEOUT', detail: 'No audio was received.' }));
  await expect(page.getByRole('alert')).toHaveText('No audio was received.');
  await expect(page.getByRole('button', { name: 'Speak' })).toBeVisible();
  await expect.poll(() => page.evaluate(() => (window as unknown as { speechTrackStops: number }).speechTrackStops)).toBe(1);

  await page.getByRole('button', { name: 'Speak' }).click();
  await expect(page.getByRole('button', { name: 'Stop recording' })).toBeVisible();
  await page.evaluate(() => (window as unknown as { disconnectSpeech: () => void }).disconnectSpeech());
  await expect(page.getByRole('alert')).toHaveText('Speech connection closed before a transcript was received.');
  await expect(page.getByRole('button', { name: 'Speak' })).toBeVisible();
  await expect.poll(() => page.evaluate(() => (window as unknown as { speechTrackStops: number }).speechTrackStops)).toBe(2);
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
