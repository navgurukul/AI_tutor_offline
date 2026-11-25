import { send } from '../../api/http';

export interface SpeechPlayer {
  unlock(): void;
  /** `onSourceStart` gets when the clip started and how long it plays for. */
  play(audio: Blob, onSourceStart?: (timestampMs: number, durationMs: number) => void): Promise<void>;
  getPlaybackPositionMs?(): number;
  isPlaying?(): boolean;
  close?(): void;
}

/** A clip as it starts playing, with its text, so the screen can follow the voice. */
export interface SpokenChunk {
  turnId: string;
  chunkId: number;
  text: string;
  durationMs: number;
  segments?: SpeechSegment[];
}

export interface SpeechSegment {
  kind: 'text' | 'formula';
  visible: string;
  spoken: string;
}

export interface SynthesizedSpeech {
  audio: Blob;
  segments?: SpeechSegment[];
}

export type SpeechMetricName =
  | 'first_text'
  | 'first_speakable_chunk'
  | 'tts_start'
  | 'audio_ready'
  | 'playback_start'
  | 'audio_source_start'
  | 'audio_queue_depth'
  | 'tts_error'
  | 'playback_error';

export interface SpeechMetric {
  name: SpeechMetricName;
  at: number;
  turnId: string;
  chunkId: number;
  value?: number;
}

export interface SpeechFailure {
  stage: 'synthesis' | 'playback';
  turnId: string;
  chunkId: number;
  error: unknown;
}

interface SpeechPipelineOptions {
  player: SpeechPlayer;
  /** Audio waiting room; text uses a larger bounded staging queue. */
  queueCapacity?: number;
  /** Override the bounded text staging capacity (primarily for queue tests). */
  textQueueCapacity?: number;
  /** Piper's speaking rate: 1 is normal, lower is slower. */
  speed?: number;
  synthesize?: (text: string, turnId: string, chunkId: number) => Promise<Blob | SynthesizedSpeech>;
  onMetric?: (metric: SpeechMetric) => void;
  onError?: (failure: SpeechFailure) => void;
  onChunkStart?: (chunk: SpokenChunk) => void;
  onPlaybackComplete?: () => void;
}

// Tutor responses are capped at 400 generated tokens. This bounded staging queue holds that
// response while the two-item audio queue is paced by playback, without delaying SSE rendering.
const DEFAULT_TEXT_QUEUE_CAPACITY = 1024;

/** Converts progressive answer text into bounded, ordered TTS synthesis and playback. */
export class SpeechPipeline {
  private readonly chunker = new SentenceChunker();
  private readonly textQueue: BoundedQueue<{ turnId: string; chunkId: number; text: string }>;
  private readonly audioQueue: BoundedQueue<{
    turnId: string;
    chunkId: number;
    text: string;
    audio: Blob;
    segments?: SpeechSegment[];
  }>;
  private readonly synthesize: (text: string, turnId: string, chunkId: number) => Promise<Blob | SynthesizedSpeech>;
  private readonly onMetric?: (metric: SpeechMetric) => void;
  private nextChunkId = 1;
  private turnId = 'unknown';
  private sawText = false;
  private sawSpeakableChunk = false;
  private closed = false;
  private settledThrough = 0;
  private readonly settledChunks = new Set<number>();
  private readonly settlementWaiters: Array<{ target: number; resolve: () => void }> = [];
  private responseFinished = false;
  private readonly drained: Promise<void>;

  constructor(private readonly options: SpeechPipelineOptions) {
    this.textQueue = new BoundedQueue(options.textQueueCapacity ?? DEFAULT_TEXT_QUEUE_CAPACITY);
    this.audioQueue = new BoundedQueue(options.queueCapacity ?? 2);
    const speed = options.speed ?? 1;
    this.synthesize =
      options.synthesize ?? ((text, turnId, chunkId) => synthesizeSpeech(text, turnId, chunkId, speed));
    this.onMetric = options.onMetric;
    this.drained = this.run();
  }

  /** Call synchronously from the user's ask action to unlock browser audio. */
  startFromUserGesture(): void {
    try {
      this.options.player.unlock();
    } catch {
      // Audio is optional; synthesis/text handling remains available.
    }
  }

  /** Associates subsequent text and speech chunks with the turn ID from `turn.started`. */
  beginTurn(turnId: string): void {
    this.turnId = turnId.trim() || 'unknown';
    this.nextChunkId = 1;
    this.sawText = false;
    this.sawSpeakableChunk = false;
    this.settledThrough = 0;
    this.settledChunks.clear();
    this.responseFinished = false;
  }

  /** Adds a streamed delta without delaying its text rendering for speech. */
  async push(fragment: string): Promise<void> {
    if (this.closed || !fragment) return;
    if (!this.sawText) {
      this.sawText = true;
      this.metric('first_text', this.turnId, this.nextChunkId);
    }
    await this.enqueue(this.chunker.feed(fragment));
  }

  /** Ends one answer while keeping the bounded workers ready for a follow-up response. */
  async finishResponse(): Promise<void> {
    if (this.closed || this.responseFinished) return;
    this.responseFinished = true;
    await this.enqueue(this.chunker.flush());
    this.textQueue.close();
    await this.waitUntilSettled(this.nextChunkId - 1);
  }

  /** Closes the workers when the tutor screen is removed. */
  async close(): Promise<void> {
    if (this.closed) {
      await this.drained;
      return;
    }
    await this.finishResponse();
    this.closed = true;
    try {
      this.options.player.close?.();
    } catch {
      // Cleanup errors must not escape into conversation teardown.
    }
    await this.drained;
  }

  /** Stops queued or in-flight playback when the turn is stopped or superseded. */
  cancel(): void {
    if (this.closed) return;
    this.closed = true;
    this.resolveSettlementWaiters();
    this.textQueue.discard();
    this.audioQueue.discard();
    this.textQueue.close();
    this.audioQueue.close();
    try {
      this.options.player.close?.();
    } catch {
      // Cleanup errors must not escape into conversation teardown.
    }
  }

  /** Resolves when all audio generated by this response has played or failed gracefully. */
  whenDrained(): Promise<void> {
    return this.drained;
  }

  private async enqueue(chunks: string[]): Promise<void> {
    for (const text of chunks) {
      const id = this.nextChunkId++;
      if (!this.sawSpeakableChunk) {
        this.sawSpeakableChunk = true;
        this.metric('first_speakable_chunk', this.turnId, id);
      }
      const accepted = await this.textQueue.put({ turnId: this.turnId, chunkId: id, text });
      if (!accepted) return;
    }
  }

  private async run(): Promise<void> {
    const playback = this.playAudio();
    try {
      for (;;) {
        const chunk = await this.textQueue.take();
        if (!chunk) break;
        this.metric('tts_start', chunk.turnId, chunk.chunkId);
        try {
          const result = await this.synthesize(chunk.text, chunk.turnId, chunk.chunkId);
          const audio = result instanceof Blob ? result : result.audio;
          const segments = result instanceof Blob ? undefined : result.segments;
          this.metric('audio_ready', chunk.turnId, chunk.chunkId);
          await this.audioQueue.put({
            turnId: chunk.turnId,
            chunkId: chunk.chunkId,
            text: chunk.text,
            audio,
            segments,
          });
          this.metric(
            'audio_queue_depth',
            chunk.turnId,
            chunk.chunkId,
            this.audioQueue.size,
          );
        } catch (error) {
          this.metric('tts_error', chunk.turnId, chunk.chunkId);
          this.reportFailure('synthesis', chunk.turnId, chunk.chunkId, error);
          this.settle(chunk.chunkId);
        }
      }
    } finally {
      this.audioQueue.close();
      await playback;
    }
  }

  private async playAudio(): Promise<void> {
    try {
      for (;;) {
        const chunk = await this.audioQueue.take();
        if (!chunk) return;
        this.metric('playback_start', chunk.turnId, chunk.chunkId);
        try {
          await this.options.player.play(chunk.audio, (at, durationMs) => {
            this.metric('audio_source_start', chunk.turnId, chunk.chunkId, undefined, at);
            try {
              this.options.onChunkStart?.({
                turnId: chunk.turnId,
                chunkId: chunk.chunkId,
                text: chunk.text,
                durationMs,
                segments: chunk.segments,
              });
            } catch {
              // Following the voice on screen must never affect speech.
            }
          });
        } catch (error) {
          this.metric('playback_error', chunk.turnId, chunk.chunkId);
          this.reportFailure('playback', chunk.turnId, chunk.chunkId, error);
        } finally {
          this.settle(chunk.chunkId);
        }
      }
    } finally {
      this.options.onPlaybackComplete?.();
    }
  }

  private async waitUntilSettled(target: number): Promise<void> {
    if (this.closed || target <= this.settledThrough) return;
    await new Promise<void>((resolve) => this.settlementWaiters.push({ target, resolve }));
  }

  private settle(chunkId: number): void {
    this.settledChunks.add(chunkId);
    while (this.settledChunks.delete(this.settledThrough + 1)) this.settledThrough += 1;
    this.resolveSettlementWaiters();
  }

  private resolveSettlementWaiters(): void {
    for (let index = this.settlementWaiters.length - 1; index >= 0; index -= 1) {
      const waiter = this.settlementWaiters[index];
      if (this.closed || (waiter && waiter.target <= this.settledThrough)) {
        this.settlementWaiters.splice(index, 1);
        waiter?.resolve();
      }
    }
  }

  private reportFailure(
    stage: SpeechFailure['stage'],
    turnId: string,
    chunkId: number,
    error: unknown,
  ): void {
    if (this.closed) return;
    try {
      this.options.onError?.({ stage, turnId, chunkId, error });
    } catch {
      // Error reporting must not interrupt later chunks.
    }
  }

  private metric(
    name: SpeechMetricName,
    turnId = this.turnId,
    chunkId = this.nextChunkId,
    value?: number,
    at = performance.now(),
  ): void {
    const metric: SpeechMetric = { name, at, turnId, chunkId };
    if (value !== undefined) metric.value = value;
    try {
      this.onMetric?.(metric);
    } catch {
      // Diagnostics must never affect speech or text.
    }
  }
}

/** Sentence/phrase boundaries parallel the backend TextChunker policy. */
export class SentenceChunker {
  static readonly MIN_CHUNK_CHARS = 16;
  static readonly MAX_CHUNK_CHARS = 180;
  private pending = '';

  feed(fragment: string): string[] {
    this.pending = normalizeWhitespace(this.pending + fragment);
    return this.drain(false);
  }

  flush(): string[] {
    return this.drain(true);
  }

  private drain(final: boolean): string[] {
    const chunks: string[] = [];
    while (this.pending) {
      const boundary = firstSpeakableBoundary(
        this.pending,
        SentenceChunker.MIN_CHUNK_CHARS,
        SentenceChunker.MAX_CHUNK_CHARS,
      );
      if (boundary === null) break;
      chunks.push(this.pending.slice(0, boundary).trim());
      this.pending = normalizeWhitespace(this.pending.slice(boundary));
    }
    if (final && this.pending.trim()) chunks.push(this.pending.trim());
    if (final) this.pending = '';
    return chunks.filter(Boolean);
  }
}

/** A FIFO with a hard item limit; producers wait for a consumer when it is full. */
export class BoundedQueue<T> {
  private readonly values: T[] = [];
  private readonly readers: Array<(value: T | undefined) => void> = [];
  private readonly writers: Array<{ value: T; resolve: (accepted: boolean) => void }> = [];
  private closed = false;

  constructor(readonly capacity: number) {
    if (!Number.isInteger(capacity) || capacity < 1) {
      throw new RangeError('queue capacity must be a positive integer');
    }
  }

  get size(): number {
    return this.values.length;
  }

  put(value: T): Promise<boolean> {
    if (this.closed) return Promise.resolve(false);
    const reader = this.readers.shift();
    if (reader) {
      reader(value);
      return Promise.resolve(true);
    }
    if (this.values.length < this.capacity) {
      this.values.push(value);
      return Promise.resolve(true);
    }
    return new Promise((resolve) => this.writers.push({ value, resolve }));
  }

  /** Admits immediately or rejects when full so an optional producer can stay non-blocking. */
  offer(value: T): boolean {
    if (this.closed) return false;
    const reader = this.readers.shift();
    if (reader) {
      reader(value);
      return true;
    }
    if (this.values.length >= this.capacity) return false;
    this.values.push(value);
    return true;
  }

  take(): Promise<T | undefined> {
    if (this.values.length) {
      const value = this.values.shift() as T;
      this.admitWriter();
      return Promise.resolve(value);
    }
    if (this.closed) return Promise.resolve(undefined);
    return new Promise((resolve) => this.readers.push(resolve));
  }

  close(): void {
    if (this.closed) return;
    this.closed = true;
    while (this.writers.length) this.writers.shift()?.resolve(false);
    if (!this.values.length) {
      while (this.readers.length) this.readers.shift()?.(undefined);
    }
  }

  discard(): void {
    this.values.length = 0;
    while (this.writers.length) this.writers.shift()?.resolve(false);
    if (this.closed) {
      while (this.readers.length) this.readers.shift()?.(undefined);
    }
  }

  private admitWriter(): void {
    if (this.closed || !this.writers.length) return;
    const writer = this.writers.shift();
    if (!writer) return;
    const reader = this.readers.shift();
    if (reader) reader(writer.value);
    else this.values.push(writer.value);
    writer.resolve(true);
  }
}

export class BrowserAudioPlayer implements SpeechPlayer {
  private context: AudioContext | null = null;
  private source: AudioBufferSourceNode | null = null;
  private disposed = false;
  private sourceStartedAtSeconds = 0;

  unlock(): void {
    if (this.disposed || typeof window === 'undefined' || !window.AudioContext) return;
    this.context ??= new window.AudioContext();
    if (this.context.state === 'suspended') void this.context.resume().catch(() => undefined);
  }

  async play(
    audio: Blob,
    onSourceStart?: (timestampMs: number, durationMs: number) => void,
  ): Promise<void> {
    this.unlock();
    if (this.disposed || !this.context) throw new Error('Web Audio is unavailable');
    const context = this.context;
    if (context.state === 'suspended') await context.resume();
    const buffer = await context.decodeAudioData(await audio.arrayBuffer());
    if (this.disposed || this.context !== context) throw new Error('Audio playback was cancelled');
    const source = context.createBufferSource();
    this.source = source;
    source.buffer = buffer;
    source.connect(context.destination);
    await new Promise<void>((resolve, reject) => {
      source.onended = () => {
        if (this.source === source) this.source = null;
        resolve();
      };
      try {
        source.start();
        this.sourceStartedAtSeconds = context.currentTime;
        onSourceStart?.(performance.now(), (buffer.duration || 0) * 1000);
      } catch (error) {
        if (this.source === source) this.source = null;
        reject(error);
      }
    });
  }

  getPlaybackPositionMs(): number {
    if (!this.context || !this.source) return 0;
    return Math.max(0, (this.context.currentTime - this.sourceStartedAtSeconds) * 1000);
  }

  isPlaying(): boolean {
    return Boolean(this.source && this.context?.state === 'running');
  }

  close(): void {
    this.disposed = true;
    try {
      this.source?.stop();
    } catch {
      // The source may have ended between playback completion and cleanup.
    }
    this.source = null;
    const context = this.context;
    this.context = null;
    if (context && context.state !== 'closed') void context.close().catch(() => undefined);
  }

}

async function synthesizeSpeech(
  text: string,
  turnId: string,
  chunkId: number,
  speed: number,
): Promise<SynthesizedSpeech> {
  const response = await send('/api/v1/speech/tts', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'audio/wav',
      'X-Turn-Id': turnId || 'unknown',
      'X-Chunk-Id': String(chunkId),
    },
    body: JSON.stringify({ text, speed }),
  });
  const audio = await response.blob();
  const encodedSegments = response.headers.get('X-Speech-Segments');
  let segments: SpeechSegment[] | undefined;
  if (encodedSegments) {
    try {
      segments = JSON.parse(decodeURIComponent(encodedSegments)) as SpeechSegment[];
    } catch {
      segments = undefined;
    }
  }
  return { audio, segments };
}

function normalizeWhitespace(text: string): string {
  return text.replace(/\r\n?/g, '\n').replace(/[^\S\n]+/g, ' ');
}

function firstSpeakableBoundary(text: string, minimum: number, maximum: number): number | null {
  for (let index = 0; index < Math.min(text.length, maximum); index += 1) {
    const char = text[index];
    const end = index + 1;
    if (
      char !== undefined &&
      '.?!'.includes(char) &&
      end >= minimum &&
      (end === text.length || /\s/.test(text[end] ?? ''))
    ) {
      const prefix = text.slice(0, end);
      if (
        (prefix.match(/\$/g)?.length ?? 0) % 2 !== 0 ||
        prefix.includes('\\(') !== prefix.includes('\\)') ||
        prefix.includes('\\[') !== prefix.includes('\\]') ||
        (prefix.match(/\{/g)?.length ?? 0) !== (prefix.match(/\}/g)?.length ?? 0)
      ) {
        continue;
      }
      return end;
    }
  }
  if (text.length < maximum) return null;
  const phrase = /[,;:]/g;
  let match: RegExpExecArray | null;
  while ((match = phrase.exec(text.slice(0, maximum)))) {
    const end = match.index + 1;
    if (end >= minimum) return end;
  }
  const space = Math.max(text.lastIndexOf(' ', maximum), text.lastIndexOf('\n', maximum));
  return space >= minimum ? space : null;
}
