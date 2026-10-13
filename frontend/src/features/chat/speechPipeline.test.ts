import { describe, expect, it, vi } from 'vitest';

import {
  BoundedQueue,
  BrowserAudioPlayer,
  SentenceChunker,
  SpeechPipeline,
  type SpeechMetric,
  type SpeechPlayer,
  type SpokenChunk,
} from './speechPipeline';

const sentence1 = 'A wire makes a magnetic field.';
const sentence2 = 'A compass needle turns near it.';
const sentence3 = 'Reversing current reverses the field.';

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

  it('flushes a final partial sentence without losing its words', () => {
    const chunker = new SentenceChunker();
    expect(chunker.feed('This final phrase is not yet complete')).toEqual([]);
    expect(chunker.flush()).toEqual(['This final phrase is not yet complete']);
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
    const pipeline = new SpeechPipeline({
      player,
      queueCapacity: 4,
      onMetric: (metric) => metrics.push(metric),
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
  });

  it('keeps text intake non-blocking when the speech queue is full', async () => {
    const player = new FakePlayer();
    const synthesis = deferred<Blob>();
    const metrics: SpeechMetric[] = [];
    const pipeline = new SpeechPipeline({
      player,
      queueCapacity: 1,
      onMetric: (metric) => metrics.push(metric),
      synthesize: () => synthesis.promise,
    });

    await pipeline.push(`${sentence1} ${sentence2}`);
    await vi.waitFor(() => expect(metrics.some(({ name }) => name === 'tts_start')).toBe(true));
    await expect(pipeline.push(` ${sentence3}`)).resolves.toBeUndefined();
    expect(metrics.some(({ name }) => name === 'speech_chunk_dropped')).toBe(true);

    synthesis.resolve(new Blob(['wav']));
    await pipeline.finishResponse();
    await pipeline.close();
    await pipeline.whenDrained();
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

    expect(chunks).toEqual([
      { turnId: 'turn-1', chunkId: 1, text: sentence1, durationMs: 1000 },
      { turnId: 'turn-1', chunkId: 2, text: sentence2, durationMs: 1000 },
    ]);
  });
});
