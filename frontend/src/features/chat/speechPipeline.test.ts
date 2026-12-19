import { describe, expect, it, vi } from 'vitest';

import * as http from '../../api/http';
import { readVoiceLevel } from '../../shared/utils/voiceLevel';
import {
  BoundedQueue,
  BrowserAudioPlayer,
  SentenceChunker,
  SpeechPipeline,
  type SpeechFailure,
  type SpeechMetric,
  type SpeechPlayer,
  type SpokenChunk,
} from './speechPipeline';

const sentence1 = 'A wire makes a magnetic field.';
const sentence2 = 'A compass needle turns near it.';
const sentence3 = 'Reversing current reverses the field.';
const electricFluxAnswer =
  "Hello! That's a great question about electricity and magnetism. Let's start with **electric flux**: imagine water flowing through a bucket; if you cover it with a net, the amount of water passing through depends on how much of the net is submerged. Similarly, electric flux measures how strongly an electric field passes through a surface area. Now, let's talk about **capacitance**. Think of a capacitor as two plates separated by a gap; it stores electrical energy like a bucket holding water. The amount of charge it can store depends on its size and the material between the plates. The main difference is that electric flux relates to how much field passes through a surface, while capacitance measures how much charge a device can hold. Both are important concepts in understanding how electricity interacts with space! How does this help you visualize these ideas better?";
const electricFluxChunks = [
  "Hello! That's a great question about electricity and magnetism.",
  "Let's start with **electric flux**:",
  'imagine water flowing through a bucket; if you cover it with a net, the amount of water passing through depends on how much of the net is submerged.',
  'Similarly, electric flux measures how strongly an electric field passes through a surface area.',
  "Now, let's talk about **capacitance**.",
  'Think of a capacitor as two plates separated by a gap; it stores electrical energy like a bucket holding water.',
  'The amount of charge it can store depends on its size and the material between the plates.',
  'The main difference is that electric flux relates to how much field passes through a surface, while capacitance measures how much charge a device can hold.',
  'Both are important concepts in understanding how electricity interacts with space!',
  'How does this help you visualize these ideas better?',
];
const newtonAnswer = `Newton's First Law, also known as the Law of Inertia, tells us that an object will keep doing exactly what it is already doing—staying still or moving at a steady speed—unless something pushes or pulls on it.

The formula for this law is written as:

If no net force acts on an object, its velocity remains constant.

- Formula: \`Fnet=0→v=constant\`
- Everyday Example: A hockey puck sliding on ice will glide forever in a straight line until it hits the wall or another puck. That's because there is very little friction to stop it!
Practice Question: If you throw a ball straight up into the air, what happens to its speed as it goes higher and higher?

This means that if all the forces acting on an object cancel each other out (their sum is zero)&#xA0;then its velocity will not change.`;

class FakePlayer implements SpeechPlayer {
  readonly clips: Blob[] = [];
  failure: Error | null = null;

  unlock(): void {}

  async play(
    audio: Blob,
    onSourceStart?: (timestampMs: number, durationMs: number) => void,
  ): Promise<void> {
    if (this.failure) throw this.failure;
    this.clips.push(audio);
    onSourceStart?.(performance.now(), 1000);
  }
}

class GatedPlayer implements SpeechPlayer {
  readonly started: Blob[] = [];
  readonly gates: Array<ReturnType<typeof deferred<void>>> = [];

  unlock(): void {}

  async play(audio: Blob): Promise<void> {
    this.started.push(audio);
    const gate = deferred<void>();
    this.gates.push(gate);
    await gate.promise;
  }
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((accept) => {
    resolve = accept;
  });
  return { promise, resolve };
}

describe('SentenceChunker', () => {
  it('accumulates small fragments, emits sentences, and preserves punctuation', () => {
    const chunker = new SentenceChunker();

    expect(chunker.feed('A wire makes a magnetic')).toEqual([]);
    expect(chunker.feed(' field. A compass needle')).toEqual([sentence1]);
    expect(chunker.feed(' turns near it!')).toEqual(['A compass needle turns near it!']);
    expect(chunker.flush()).toEqual([]);
  });

  it('keeps speech sentences intact when deltas arrive word by word', () => {
    const chunker = new SentenceChunker();
    const fragments = ['A', ' wire', ' makes', ' a', ' magnetic', ' field.', ' A', ' compass',
      ' needle', ' turns', ' near', ' it.'];

    expect([...fragments.flatMap((fragment) => chunker.feed(fragment)), ...chunker.flush()])
      .toEqual([sentence1, sentence2]);
  });

  it('flushes a final partial sentence without losing its words', () => {
    const chunker = new SentenceChunker();
    expect(chunker.feed('This final phrase is not yet complete')).toEqual([]);
    expect(chunker.flush()).toEqual(['This final phrase is not yet complete']);
  });

  it('keeps a formula together when dollar delimiters arrive across fragments', () => {
    const chunker = new SentenceChunker();
    const chunks = [
      ...chunker.feed('The formula is $\\frac{1}{C_{'),
      ...chunker.feed('eff}} = \\frac{1}{C_1}$ remains useful.'),
      ...chunker.flush(),
    ];

    expect(chunks).toEqual([
      'The formula is $\\frac{1}{C_{eff}} = \\frac{1}{C_1}$ remains useful.',
    ]);
  });

  it('preserves dollar-delimited arithmetic and unit expressions in a full tutor response', () => {
    const chunker = new SentenceChunker();
    const response =
      'The equation is $100÷10=10$. The rate is $100 meters÷10 seconds$. The answer is ten.';
    const chunks = [...chunker.feed(response), ...chunker.flush()];

    expect(chunks).toEqual([
      'The equation is $100÷10=10$.',
      'The rate is $100 meters÷10 seconds$.',
      'The answer is ten.',
    ]);
  });

  it('strips Markdown table dividers and turns rows into pause-separated speech chunks', () => {
    const chunker = new SentenceChunker();
    const chunks = [
      ...chunker.feed('Here is the difference:\n\n| Property | Proton'),
      ...chunker.feed(' | Neutron |\n|---|---|---|\n| Symbol | $p^+$ | $n^0$ |\n'),
      ...chunker.feed('\nWhich is neutral?'),
      ...chunker.flush(),
    ];

    const joined = chunks.join(' ');
    expect(joined).not.toContain('|');
    expect(joined).not.toContain('---');
    expect(joined).toContain('Property, Proton, Neutron.');
    expect(joined).toContain('Symbol, $p^+$, $n^0$.');
    expect(joined).toContain('Which is neutral?');
  });

  it('leaves a | in a sentence alone: it is not a table row', () => {
    // Review of #55: "The value |x| is 2" was spoken as "The value, x, is 2".
    const chunker = new SentenceChunker();
    const joined = [...chunker.feed('The value |x| is 2 here.\nChoose A || B.\n'), ...chunker.flush()].join(' ');

    expect(joined).toContain('The value |x| is 2 here.');
    expect(joined).toContain('Choose A || B.');
  });

  it('leaves a line of absolute values alone: bars at both ends do not make it a row', () => {
    // Review of bacccb3: "|−5| = |5|" was spoken as "−5, =, 5."
    const chunker = new SentenceChunker();
    const joined = [...chunker.feed('|−5| = |5|\n|a+b| ≤ |a| + |b|\n'), ...chunker.flush()].join(' ');

    expect(joined).toContain('|−5| = |5|');
    expect(joined).toContain('|a+b| ≤ |a| + |b|');
  });

  it('keeps price cells apart in a table row', () => {
    const chunker = new SentenceChunker();
    const joined = [
      ...chunker.feed('| Item | Price | Offer |\n|---|---|---|\n| Pen | $5 | $6 |\n'),
      ...chunker.flush(),
    ].join(' ');

    expect(joined).not.toContain('|');
    expect(joined).toContain('Pen, $5, $6.');
  });

  it('cleans rows without spaces that arrive after their divider', () => {
    // Review of the fix: the divider was in an earlier chunk, so "|3|4|" kept its pipes.
    const chunker = new SentenceChunker();
    const joined = [
      ...chunker.feed('|A|B|\n|---|---|\n'),
      ...chunker.feed('|3|4|\n'),
      ...chunker.feed('|5|6|\n'),
      ...chunker.flush(),
    ].join(' ');

    expect(joined).not.toContain('|');
    expect(joined).toContain('3, 4.');
    expect(joined).toContain('5, 6.');
  });

  it('keeps display maths whole in a table row', () => {
    // Review of bacccb3: "$$" in a string replacement is one "$", so $$V = I R$$ became $V = I R$.
    const chunker = new SentenceChunker();
    const joined = [
      ...chunker.feed('| Law | Formula |\n|---|---|\n| Ohm | $$V = I R$$ |\n'),
      ...chunker.flush(),
    ].join(' ');

    expect(joined).toContain('Ohm, $$V = I R$$.');
  });
});

describe('BoundedQueue', () => {
  it('keeps FIFO order and refuses offers beyond its fixed capacity', async () => {
    const queue = new BoundedQueue<number>(2);

    expect(queue.offer(1)).toBe(true);
    expect(queue.offer(2)).toBe(true);
    expect(queue.offer(3)).toBe(false);
    expect(queue.size).toBe(2);
    expect(await queue.take()).toBe(1);
    expect(queue.offer(3)).toBe(true);
    expect(await queue.take()).toBe(2);
    expect(await queue.take()).toBe(3);
  });

  it('blocks a waiting producer until a consumer makes room', async () => {
    const queue = new BoundedQueue<string>(1);
    queue.offer('first');
    let admitted = false;
    const waiting = queue.put('second').then((result) => {
      admitted = result;
    });

    expect(admitted).toBe(false);
    expect(await queue.take()).toBe('first');
    await waiting;
    expect(admitted).toBe(true);
    expect(await queue.take()).toBe('second');
  });
});

describe('BrowserAudioPlayer', () => {
  it('decodes WAV blobs and plays them through Web Audio without physical output', async () => {
    const sources: Array<{ started: boolean }> = [];
    class MockAudioContext {
      state: AudioContextState = 'running';
      destination = {};

      async decodeAudioData(): Promise<AudioBuffer> {
        return {} as AudioBuffer;
      }

      createBufferSource() {
        const source = {
          buffer: null as AudioBuffer | null,
          onended: null as (() => void) | null,
          connect: () => undefined,
          start() {
            sources.push({ started: true });
            this.onended?.();
          },
          stop: () => undefined,
        };
        return source as unknown as AudioBufferSourceNode;
      }

      async close(): Promise<void> {
        this.state = 'closed';
      }
    }
    vi.stubGlobal('window', { AudioContext: MockAudioContext });

    try {
      const player = new BrowserAudioPlayer();
      player.unlock();
      await player.play(new Blob(['wav']));
      player.close();

      expect(sources).toEqual([{ started: true }]);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('passes the voice through a level analyser, so the mascot can follow how loud it is', async () => {
    const analyser = {
      fftSize: 0,
      connect: vi.fn(),
      getFloatTimeDomainData: (samples: Float32Array) => samples.fill(0.1),
    };
    let connectedTo: unknown = null;
    let end: (() => void) | null = null;
    class MockAudioContext {
      state: AudioContextState = 'running';
      destination = {};
      currentTime = 0;

      async decodeAudioData(): Promise<AudioBuffer> {
        return { duration: 1 } as AudioBuffer;
      }

      createAnalyser() {
        return analyser as unknown as AnalyserNode;
      }

      createBufferSource() {
        const source = {
          buffer: null as AudioBuffer | null,
          onended: null as (() => void) | null,
          connect: (node: unknown) => {
            connectedTo = node;
          },
          start() {
            end = () => this.onended?.();
          },
          stop: () => undefined,
        };
        return source as unknown as AudioBufferSourceNode;
      }

      async close(): Promise<void> {
        this.state = 'closed';
      }
    }
    vi.stubGlobal('window', { AudioContext: MockAudioContext });

    try {
      const player = new BrowserAudioPlayer();
      const playing = player.play(new Blob(['wav']));
      await vi.waitFor(() => expect(end).not.toBeNull());
      expect(connectedTo).toBe(analyser);
      expect(analyser.connect).toHaveBeenCalledWith(expect.anything());
      expect(readVoiceLevel()).toBeCloseTo(0.1);
      end!();
      await playing;
      expect(readVoiceLevel()).toBe(0);
      player.close();
      expect(readVoiceLevel()).toBeNull();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('stops an active audio source immediately when the player is closed', async () => {
    let started = false;
    let stopped = false;
    class MockAudioContext {
      state: AudioContextState = 'running';
      currentTime = 0;
      destination = {};

      async decodeAudioData(): Promise<AudioBuffer> {
        return { duration: 1 } as AudioBuffer;
      }

      createBufferSource() {
        const source = {
          buffer: null as AudioBuffer | null,
          onended: null as (() => void) | null,
          connect: () => undefined,
          start() {
            started = true;
          },
          stop() {
            stopped = true;
            this.onended?.();
          },
        };
        return source as unknown as AudioBufferSourceNode;
      }

      async close(): Promise<void> {
        this.state = 'closed';
      }
    }
    vi.stubGlobal('window', { AudioContext: MockAudioContext });

    try {
      const player = new BrowserAudioPlayer();
      const playback = player.play(new Blob(['wav']));
      await vi.waitFor(() => expect(started).toBe(true));

      player.close();
      await playback;

      expect(stopped).toBe(true);
      expect(player.isPlaying()).toBe(false);
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe('SpeechPipeline', () => {
  it('correlates browser events with the SSE turn and speech chunk IDs', async () => {
    const metrics: SpeechMetric[] = [];
    const pipeline = new SpeechPipeline({
      player: new FakePlayer(),
      onMetric: (metric) => metrics.push(metric),
      synthesize: async () => new Blob(['wav']),
    });
    pipeline.beginTurn('turn-789');

    await pipeline.push(sentence1);
    await pipeline.finishResponse();
    await pipeline.close();
    await pipeline.whenDrained();

    expect(metrics.map(({ name }) => name)).toEqual([
      'first_text',
      'first_speakable_chunk',
      'tts_start',
      'audio_ready',
      'playback_start',
      'audio_source_start',
      'audio_queue_depth',
    ]);
    expect(metrics.every(({ turnId, chunkId }) => turnId === 'turn-789' && chunkId === 1)).toBe(
      true,
    );
    expect(metrics.every(({ at }) => Number.isFinite(at))).toBe(true);
  });

  it('starts synthesis as soon as a sentence is available, before response completion', async () => {
    const player = new FakePlayer();
    const synthesis = deferred<Blob>();
    const synthesize = vi.fn(() => synthesis.promise);
    const pipeline = new SpeechPipeline({ player, synthesize });

    await pipeline.push(sentence1);
    await vi.waitFor(() =>
      expect(synthesize).toHaveBeenCalledWith(sentence1, 'unknown', 1),
    );
    expect(synthesize).toHaveBeenCalledTimes(1);

    synthesis.resolve(new Blob(['wav']));
    await pipeline.finishResponse();
    await pipeline.close();
    await pipeline.whenDrained();
    expect(player.clips).toHaveLength(1);
  });

  it('processes multiple chunks in order and isolates synthesis and playback errors', async () => {
    const player = new FakePlayer();
    player.failure = new Error('audio output is unavailable');
    const calls: string[] = [];
    const metrics: SpeechMetric[] = [];
    const failures: SpeechFailure[] = [];
    const pipeline = new SpeechPipeline({
      player,
      queueCapacity: 4,
      onMetric: (metric) => metrics.push(metric),
      onError: (failure) => failures.push(failure),
      synthesize: async (text) => {
        calls.push(text);
        if (text === sentence2) throw new Error('Piper failed for one phrase');
        return new Blob([text]);
      },
    });

    await pipeline.push(`${sentence1} ${sentence2} ${sentence3}`);
    await pipeline.finishResponse();
    await pipeline.close();
    await pipeline.whenDrained();

    expect(calls).toEqual([sentence1, sentence2, sentence3]);
    expect(metrics.map(({ name }) => name)).toContain('first_speakable_chunk');
    expect(metrics.map(({ name }) => name)).toContain('playback_start');
    expect(metrics.map(({ name }) => name)).toContain('tts_error');
    expect(metrics.map(({ name }) => name)).toContain('playback_error');
    expect(failures.map(({ stage, chunkId }) => [stage, chunkId])).toEqual([
      ['playback', 1],
      ['synthesis', 2],
      ['playback', 3],
    ]);
  });

  it.each([
    { label: 'Normal', speed: 1 },
    { label: 'NormalSlow', speed: 0.85 },
  ])('submits and plays the complete Newton response in order at $label speed', async ({ speed }) => {
    const sent: string[] = [];
    const player = new FakePlayer();
    const started: SpokenChunk[] = [];
    const failures: SpeechFailure[] = [];
    const send = vi.spyOn(http, 'send').mockImplementation(async (_path, init) => {
      const request = JSON.parse(String(init.body)) as { text: string; speed: number };
      expect(request.speed).toBe(speed);
      sent.push(request.text);
      return new Response(new Blob([request.text]));
    });
    const pipeline = new SpeechPipeline({
      player,
      speed,
      onChunkStart: (chunk) => started.push(chunk),
      onError: (failure) => failures.push(failure),
    });
    pipeline.beginTurn('newton-turn');

    try {
      for (let offset = 0; offset < newtonAnswer.length; offset += 19) {
        await pipeline.push(newtonAnswer.slice(offset, offset + 19));
      }
      await pipeline.finishResponse();
      await pipeline.close();
      await pipeline.whenDrained();

      const completeText = sent.map((chunk) => chunk.trim()).join(' ');
      expect(completeText.replace(/\s+/g, ' ')).toBe(newtonAnswer.replace(/\s+/g, ' ').trim());
      expect(sent.some((chunk) => chunk.includes('Fnet=0→v=constant'))).toBe(true);
      expect(sent.some((chunk) => chunk.includes('Everyday Example:') && chunk.includes('hockey puck'))).toBe(true);
      expect(sent.some((chunk) => chunk.includes('\n- Everyday Example:'))).toBe(true);
      expect(sent.some((chunk) => chunk.includes('&#xA0;'))).toBe(true);
      expect(await Promise.all(player.clips.map((clip) => clip.text()))).toEqual(sent);
      expect(started.map((chunk) => chunk.text)).toEqual(sent);
      expect(started.map((chunk) => chunk.chunkId)).toEqual(
        sent.map((_, index) => index + 1),
      );
      expect(failures).toEqual([]);
      expect(send.mock.calls).toHaveLength(sent.length);
      for (const [index, [path, init]] of send.mock.calls.entries()) {
        expect(path).toBe('/api/v1/speech/tts');
        expect(JSON.parse(String(init.body))).toEqual(
          expect.objectContaining({ speed }),
        );
        expect(init.headers).toEqual(
          expect.objectContaining({
            'Content-Type': 'application/json',
            Accept: 'audio/wav',
            'X-Turn-Id': 'newton-turn',
            'X-Chunk-Id': String(index + 1),
          }),
        );
      }
    } finally {
      pipeline.cancel();
      vi.restoreAllMocks();
    }
  });

  it('sends the runner response chunks to TTS in the same order without currency text', async () => {
    const source = 'A runner covers 100 meters in 10 seconds. Calculate the average speed.';
    const expected = [
      'A runner covers 100 meters in 10 seconds.',
      'Calculate the average speed.',
    ];
    const player = new FakePlayer();
    const requests: string[] = [];
    const started: SpokenChunk[] = [];
    const send = vi.spyOn(http, 'send').mockImplementation(async (_path, init) => {
      const body = JSON.parse(String(init.body)) as { text: string };
      requests.push(body.text);
      const bytes = new TextEncoder().encode(body.text);
      const digest = await crypto.subtle.digest('SHA-256', bytes);
      const hash = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('');
      const requestId = (init.headers as Record<string, string>)['X-Request-Id'];
      return new Response(new Blob([bytes]), {
        headers: { 'X-Request-Id': requestId ?? '', 'X-Audio-Sha256': hash },
      });
    });
    const pipeline = new SpeechPipeline({
      player,
      responseId: 'runner-response',
      onChunkStart: (chunk) => started.push(chunk),
    });
    pipeline.beginTurn('runner-turn');

    try {
      await pipeline.push(source);
      await pipeline.finishResponse();
      await pipeline.close();
      await pipeline.whenDrained();

      expect(requests).toEqual(expected);
      expect(await Promise.all(player.clips.map((clip) => clip.text()))).toEqual(expected);
      expect(started.map((chunk) => chunk.responseId)).toEqual([
        'runner-response',
        'runner-response',
      ]);
      expect(started.map((chunk) => chunk.playbackOrder)).toEqual([1, 2]);
      expect(started.map((chunk) => chunk.audioSha256)).toEqual(
        await Promise.all(
          expected.map(async (text) => {
            const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
            return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('');
          }),
        ),
      );
      expect(started.every((chunk) => chunk.requestId)).toBe(true);
      expect(new Set(started.map((chunk) => chunk.requestId)).size).toBe(2);
      expect(send.mock.calls.map(([, init]) => init.headers)).toEqual(
        expected.map((_, index) =>
          expect.objectContaining({
            'X-Turn-Id': 'runner-turn',
            'X-Chunk-Id': String(index + 1),
          }),
        ),
      );
    } finally {
      pipeline.cancel();
      vi.restoreAllMocks();
    }
  });

  it('reports a failed synthesis chunk while continuing later playback', async () => {
    const failures: SpeechFailure[] = [];
    const player = new FakePlayer();
    const pipeline = new SpeechPipeline({
      player,
      queueCapacity: 4,
      onError: (failure) => failures.push(failure),
      synthesize: async (text) => {
        if (text === sentence2) throw new Error('Piper unavailable');
        return new Blob([text]);
      },
    });

    await pipeline.push(`${sentence1} ${sentence2} ${sentence3}`);
    await pipeline.finishResponse();
    await pipeline.close();
    await pipeline.whenDrained();

    expect(await Promise.all(player.clips.map((clip) => clip.text()))).toEqual([
      sentence1,
      sentence3,
    ]);
    expect(failures).toEqual([
      {
        stage: 'synthesis',
        turnId: 'unknown',
        chunkId: 2,
        error: expect.objectContaining({ message: 'Piper unavailable' }),
      },
    ]);
  });

  it('synthesizes and plays all ten FIFO chunks with a full text queue and slow audio consumer', async () => {
    const phrases = electricFluxChunks;
    const player = new GatedPlayer();
    const synthesized: string[] = [];
    const pipeline = new SpeechPipeline({
      player,
      queueCapacity: 1,
      textQueueCapacity: 1,
      synthesize: async (text) => {
        synthesized.push(text);
        return new Blob([text]);
      },
    });

    const pushing = pipeline.push(electricFluxAnswer);
    const finishing = pushing.then(() => pipeline.finishResponse());
    for (let index = 0; index < phrases.length; index += 1) {
      await vi.waitFor(() => expect(player.started.length).toBeGreaterThan(index));
      expect(player.started.length).toBeLessThanOrEqual(index + 1);
      player.gates[index]?.resolve();
    }
    await pushing;
    await finishing;
    await pipeline.close();

    expect(synthesized).toEqual(phrases);
    await expect(Promise.all(player.started.map((blob) => blob.text()))).resolves.toEqual(phrases);
  });

  it('plays a long math response through the final chunk before finishing', async () => {
    const response = [
      'The expression $a^2 + b^2 = c^2$ relates the sides of a right triangle.',
      'For numbers, $10^2 + 10^2 = 200$. A subscript such as x_i identifies a term.',
      'Practice question: if x_i is 5, evaluate the expression and explain each step.',
      'Refer to Chapter 3, page 42, and compare your answer with the worked example.',
      ...Array.from({ length: 8 }, (_, index) =>
        `Paragraph ${index + 1}: explain why the result follows from the previous step.`,
      ),
    ].join('\n\n');
    const chunker = new SentenceChunker();
    const expected = [...chunker.feed(response), ...chunker.flush()];
    const finalPlayback = deferred<void>();
    const synthesized: string[] = [];
    const played: string[] = [];
    let finalStarted = false;
    let finished = false;
    const player: SpeechPlayer = {
      unlock() {},
      async play(audio) {
        const text = await audio.text();
        played.push(text);
        if (played.length === expected.length) {
          finalStarted = true;
          await finalPlayback.promise;
        }
      },
    };
    const pipeline = new SpeechPipeline({
      player,
      queueCapacity: 1,
      textQueueCapacity: 1,
      synthesize: async (text) => {
        synthesized.push(text);
        return new Blob([text]);
      },
    });

    const pushing = pipeline.push(response);
    const finishing = pushing.then(() => pipeline.finishResponse()).then(() => { finished = true; });
    await vi.waitFor(() => expect(finalStarted).toBe(true));
    expect(expected.length).toBeGreaterThan(10);
    expect(synthesized).toEqual(expected);
    expect(played).toEqual(expected);
    expect(finished).toBe(false);
    finalPlayback.resolve();
    await finishing;
    expect(finished).toBe(true);
    await pipeline.close();
    await pipeline.whenDrained();
  });

  it('keeps answer intake independent of a stalled speech queue within the bounded response staging limit', async () => {
    const synthesis = deferred<Blob>();
    const pipeline = new SpeechPipeline({
      player: new FakePlayer(),
      queueCapacity: 1,
      synthesize: () => synthesis.promise,
    });
    const longAnswer = Array.from({ length: 10 }, (_, index) => `Sentence number ${index + 1} explains the concept.`).join(' ');

    await expect(pipeline.push(longAnswer)).resolves.toBeUndefined();
    synthesis.resolve(new Blob(['wav']));
    await pipeline.finishResponse();
    await pipeline.close();
  });

  it('releases a producer waiting on a full text queue when cancelled', async () => {
    const synthesis = deferred<Blob>();
    const pipeline = new SpeechPipeline({
      player: new FakePlayer(),
      textQueueCapacity: 1,
      synthesize: () => synthesis.promise,
    });
    let pushed = false;
    const pushing = pipeline.push(`${sentence1} ${sentence2} ${sentence3}`).then(() => { pushed = true; });

    await vi.waitFor(() => expect(pushed).toBe(false));
    pipeline.cancel();
    await expect(pushing).resolves.toBeUndefined();
    synthesis.resolve(new Blob(['wav']));
    await expect(pipeline.whenDrained()).resolves.toBeUndefined();
  });

  it('does not complete a response until every accepted chunk finishes playback', async () => {
    const player = new GatedPlayer();
    const pipeline = new SpeechPipeline({
      player,
      queueCapacity: 4,
      textQueueCapacity: 4,
      synthesize: async (text) => new Blob([text]),
    });
    await pipeline.push(`${sentence1} ${sentence2} ${sentence3}`);
    let finished = false;
    const finishing = pipeline.finishResponse().then(() => { finished = true; });

    for (let index = 0; index < 3; index += 1) {
      await vi.waitFor(() => expect(player.started.length).toBeGreaterThan(index));
      expect(finished).toBe(false);
      player.gates[index]?.resolve();
    }
    await finishing;
    expect(finished).toBe(true);
    await pipeline.close();
  });

  it('reports each clip with its text and length as it starts playing', async () => {
    const chunks: SpokenChunk[] = [];
    const pipeline = new SpeechPipeline({
      player: new FakePlayer(),
      queueCapacity: 4,
      onChunkStart: (chunk) => chunks.push(chunk),
      synthesize: async (text) => new Blob([text]),
    });
    pipeline.beginTurn('turn-1');

    await pipeline.push(`${sentence1} ${sentence2}`);
    await pipeline.finishResponse();
    await pipeline.close();
    await pipeline.whenDrained();

    expect(chunks).toMatchObject([
      {
        responseId: 'unknown',
        turnId: 'turn-1',
        chunkId: 1,
        playbackOrder: 1,
        text: sentence1,
        durationMs: 1000,
      },
      {
        responseId: 'unknown',
        turnId: 'turn-1',
        chunkId: 2,
        playbackOrder: 2,
        text: sentence2,
        durationMs: 1000,
      },
    ]);
  });

  it('reports completion after all queued chunks finish', async () => {
    let completions = 0;
    const pipeline = new SpeechPipeline({
      player: new FakePlayer(),
      queueCapacity: 4,
      onPlaybackComplete: () => { completions += 1; },
      synthesize: async (text) => new Blob([text]),
    });

    await pipeline.push(`${sentence1} ${sentence2}`);
    await pipeline.finishResponse();
    await pipeline.close();
    await pipeline.whenDrained();

    expect(completions).toBe(1);
  });
});
