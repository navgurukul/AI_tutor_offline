import { send } from '../../api/http';
import { clearVoiceLevelReader, setVoiceLevelReader } from '../../shared/utils/voiceLevel';

export interface SpeechPlayer {
  unlock(): void;
  /** `onSourceStart` gets when the clip started and how long it plays for. */
  play(
    audio: Blob,
    onSourceStart?: (timestampMs: number, durationMs: number) => void,
    diagnostics?: AudioPlaybackDiagnostics,
  ): Promise<void>;
  getPlaybackPositionMs?(): number;
  isPlaying?(): boolean;
  close?(): void;
}

/** A clip as it starts playing, with its text, so the screen can follow the voice. */
export interface SpokenChunk {
  responseId: string;
  turnId: string;
  chunkId: number;
  requestId?: string;
  playbackOrder: number;
  audioBlobId: string;
  audioSha256?: string;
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
  requestId?: string;
  audioBlobId?: string;
  audioSha256?: string;
  backendAudioSha256?: string | null;
}

export interface AudioPlaybackDiagnostics {
  responseId: string;
  turnId: string;
  chunkId: number;
  requestId?: string;
  playbackOrder?: number;
  audioBlobId: string;
  audioSha256?: string;
  backendAudioSha256?: string | null;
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
  /** UI message ID that owns this playback response. */
  responseId?: string;
  /** Diagnostic-only current-response check supplied by the UI owner. */
  isActiveResponse?: () => boolean;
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
let nextAudioBlobId = 1;
let nextDiagnosticRequestId = 1;
const audioBlobIds = new WeakMap<Blob, string>();

function identifyAudioBlob(audio: Blob): string {
  const existing = audioBlobIds.get(audio);
  if (existing) return existing;
  const identity = `tts-audio-${nextAudioBlobId++}`;
  audioBlobIds.set(audio, identity);
  return identity;
}

function diagnosticLog(event: string, details: Record<string, unknown>): void {
  if (!import.meta.env.DEV || import.meta.env.MODE === 'test') return;
  console.info(`[TTS-DIAGNOSTIC] ${JSON.stringify({ event, ...details })}`);
}

function playbackDiagnosticFields(
  diagnostics: AudioPlaybackDiagnostics | undefined,
): Record<string, unknown> {
  if (!diagnostics) return {};
  return {
    response_id: diagnostics.responseId,
    turn_id: diagnostics.turnId,
    chunk_index: diagnostics.chunkId,
    request_id: diagnostics.requestId,
    playback_order: diagnostics.playbackOrder,
    audio_blob_id: diagnostics.audioBlobId,
    audio_sha256: diagnostics.audioSha256,
    backend_audio_sha256: diagnostics.backendAudioSha256,
  };
}

async function sha256Blob(audio: Blob): Promise<string | undefined> {
  if (!import.meta.env.DEV || !globalThis.crypto?.subtle) return undefined;
  try {
    const digest = await globalThis.crypto.subtle.digest('SHA-256', await audio.arrayBuffer());
    return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('');
  } catch {
    return undefined;
  }
}

/** Converts progressive answer text into bounded, ordered TTS synthesis and playback. */
export class SpeechPipeline {
  private readonly chunker = new SentenceChunker();
  private readonly textQueue: BoundedQueue<{ turnId: string; chunkId: number; text: string }>;
  private readonly audioQueue: BoundedQueue<{
    responseId: string;
    turnId: string;
    chunkId: number;
    requestId?: string;
    playbackOrder: number;
    audioBlobId: string;
    audioSha256?: string;
    backendAudioSha256?: string | null;
    text: string;
    audio: Blob;
    segments?: SpeechSegment[];
  }>;
  private readonly synthesize: (text: string, turnId: string, chunkId: number) => Promise<Blob | SynthesizedSpeech>;
  private readonly onMetric?: (metric: SpeechMetric) => void;
  private readonly responseId: string;
  private nextChunkId = 1;
  private nextPlaybackOrder = 1;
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
    this.responseId = options.responseId ?? 'unknown';
    this.textQueue = new BoundedQueue(options.textQueueCapacity ?? DEFAULT_TEXT_QUEUE_CAPACITY);
    this.audioQueue = new BoundedQueue(options.queueCapacity ?? 2);
    const speed = options.speed ?? 1;
    this.synthesize =
      options.synthesize ??
      ((text, turnId, chunkId) =>
        synthesizeSpeech(
          text,
          turnId,
          chunkId,
          speed,
          this.responseId,
          () => this.isActiveResponse(),
        ));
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
    diagnosticLog('response_turn_bound', {
      response_id: this.responseId,
      turn_id: this.turnId,
      active_response_id: this.activeResponseId(),
    });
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
    diagnosticLog('response_cancelled', {
      response_id: this.responseId,
      turn_id: this.turnId,
      active_response_id: this.activeResponseId(),
      text_queue_depth: this.textQueue.size,
      audio_queue_depth: this.audioQueue.size,
    });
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
        diagnosticLog('tts_chunk_start', {
          response_id: this.responseId,
          turn_id: chunk.turnId,
          chunk_index: chunk.chunkId,
          active_response_id: this.activeResponseId(),
          text: chunk.text,
        });
        this.metric('tts_start', chunk.turnId, chunk.chunkId);
        try {
          const result = await this.synthesize(chunk.text, chunk.turnId, chunk.chunkId);
          const audio = result instanceof Blob ? result : result.audio;
          const segments = result instanceof Blob ? undefined : result.segments;
          const requestId = result instanceof Blob ? undefined : result.requestId;
          const audioBlobId =
            result instanceof Blob ? identifyAudioBlob(audio) : (result.audioBlobId ?? identifyAudioBlob(audio));
          const audioSha256 = result instanceof Blob ? undefined : result.audioSha256;
          const backendAudioSha256 = result instanceof Blob ? undefined : result.backendAudioSha256;
          const playbackOrder = this.nextPlaybackOrder++;
          this.metric('audio_ready', chunk.turnId, chunk.chunkId);
          const accepted = await this.audioQueue.put({
            responseId: this.responseId,
            turnId: chunk.turnId,
            chunkId: chunk.chunkId,
            requestId,
            playbackOrder,
            audioBlobId,
            audioSha256,
            backendAudioSha256,
            text: chunk.text,
            audio,
            segments,
          });
          diagnosticLog(accepted ? 'audio_enqueued' : 'audio_enqueue_rejected', {
            response_id: this.responseId,
            turn_id: chunk.turnId,
            chunk_index: chunk.chunkId,
            request_id: requestId,
            playback_order: playbackOrder,
            audio_blob_id: audioBlobId,
            audio_sha256: audioSha256,
            backend_audio_sha256: backendAudioSha256,
            audio_hash_matches_backend:
              audioSha256 && backendAudioSha256 ? audioSha256 === backendAudioSha256 : undefined,
            active_response_id: this.activeResponseId(),
            queue_depth: this.audioQueue.size,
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
        const playbackDiagnostics: AudioPlaybackDiagnostics = {
          responseId: chunk.responseId,
          turnId: chunk.turnId,
          chunkId: chunk.chunkId,
          requestId: chunk.requestId,
          playbackOrder: chunk.playbackOrder,
          audioBlobId: chunk.audioBlobId,
          audioSha256: chunk.audioSha256,
          backendAudioSha256: chunk.backendAudioSha256,
        };
        diagnosticLog('playback_start', {
          response_id: chunk.responseId,
          turn_id: chunk.turnId,
          chunk_index: chunk.chunkId,
          request_id: chunk.requestId,
          playback_order: chunk.playbackOrder,
          audio_blob_id: chunk.audioBlobId,
          audio_sha256: chunk.audioSha256,
          backend_audio_sha256: chunk.backendAudioSha256,
          audio_hash_matches_backend:
            chunk.audioSha256 && chunk.backendAudioSha256
              ? chunk.audioSha256 === chunk.backendAudioSha256
              : undefined,
          active_response_id: this.activeResponseId(),
          is_active_response: this.isActiveResponse(),
          audio_url: null,
          player: 'AudioBufferSourceNode',
        });
        this.metric('playback_start', chunk.turnId, chunk.chunkId);
        try {
          await this.options.player.play(chunk.audio, (at, durationMs) => {
            diagnosticLog('audio_source_started', {
              response_id: chunk.responseId,
              turn_id: chunk.turnId,
              chunk_index: chunk.chunkId,
              request_id: chunk.requestId,
              playback_order: chunk.playbackOrder,
              audio_blob_id: chunk.audioBlobId,
              audio_sha256: chunk.audioSha256,
              active_response_id: this.activeResponseId(),
              is_active_response: this.isActiveResponse(),
              started_at_ms: at,
              duration_ms: durationMs,
            });
            this.metric('audio_source_start', chunk.turnId, chunk.chunkId, undefined, at);
            try {
              this.options.onChunkStart?.({
                responseId: chunk.responseId,
                turnId: chunk.turnId,
                chunkId: chunk.chunkId,
                requestId: chunk.requestId,
                playbackOrder: chunk.playbackOrder,
                audioBlobId: chunk.audioBlobId,
                audioSha256: chunk.audioSha256,
                text: chunk.text,
                durationMs,
                segments: chunk.segments,
              });
            } catch {
              // Following the voice on screen must never affect speech.
            }
          }, playbackDiagnostics);
          diagnosticLog('playback_end', {
            response_id: chunk.responseId,
            turn_id: chunk.turnId,
            chunk_index: chunk.chunkId,
            request_id: chunk.requestId,
            playback_order: chunk.playbackOrder,
            audio_blob_id: chunk.audioBlobId,
            active_response_id: this.activeResponseId(),
            is_active_response: this.isActiveResponse(),
          });
        } catch (error) {
          diagnosticLog('playback_failed', {
            response_id: chunk.responseId,
            turn_id: chunk.turnId,
            chunk_index: chunk.chunkId,
            request_id: chunk.requestId,
            playback_order: chunk.playbackOrder,
            audio_blob_id: chunk.audioBlobId,
            active_response_id: this.activeResponseId(),
            error_type: error instanceof Error ? error.name : typeof error,
          });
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
    error?: unknown,
  ): void {
    if (this.closed) return;
    try {
      this.options.onError?.({ stage, turnId, chunkId, error });
    } catch {
      // Error reporting must not interrupt later chunks.
    }
  }

  private activeResponseId(): string | null {
    return this.isActiveResponse() ? this.responseId : null;
  }

  private isActiveResponse(): boolean {
    try {
      return this.options.isActiveResponse?.() ?? true;
    } catch {
      return false;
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
  private rawTail = '';

  feed(fragment: string): string[] {
    if (!fragment) return [];
    const combined = this.rawTail + fragment;
    if (hasNonMathPipe(combined)) {
      const lastNewline = combined.lastIndexOf('\n');
      if (lastNewline >= 0) {
        const completeLines = combined.slice(0, lastNewline + 1);
        this.rawTail = combined.slice(lastNewline + 1);
        this.pending = normalizeWhitespace(this.pending + cleanTableChunkText(completeLines));
      } else if (combined.length >= SentenceChunker.MAX_CHUNK_CHARS) {
        this.rawTail = '';
        this.pending = normalizeWhitespace(this.pending + cleanTableChunkText(combined));
      } else {
        this.rawTail = combined;
      }
    } else {
      this.rawTail = '';
      this.pending = normalizeWhitespace(this.pending + combined);
    }
    return this.drain(false);
  }

  flush(): string[] {
    if (this.rawTail) {
      this.pending = normalizeWhitespace(this.pending + cleanTableChunkText(this.rawTail));
      this.rawTail = '';
    }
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
  // Sits between the voice and the speakers, passing it through unchanged, so the mascot's mouth
  // can follow how loud it is (shared/utils/voiceLevel).
  private analyser: AnalyserNode | null = null;
  private samples: Float32Array<ArrayBuffer> | null = null;
  private readonly readLevel = (): number => {
    if (!this.source || !this.analyser || !this.samples) return 0;
    this.analyser.getFloatTimeDomainData(this.samples);
    let sum = 0;
    for (const sample of this.samples) sum += sample * sample;
    return Math.sqrt(sum / this.samples.length);
  };
  private disposed = false;
  private sourceStartedAtSeconds = 0;
  private nextAudioSourceId = 1;

  unlock(): void {
    if (this.disposed || typeof window === 'undefined' || !window.AudioContext) return;
    this.context ??= new window.AudioContext();
    if (this.context.state === 'suspended') void this.context.resume().catch(() => undefined);
  }

  async play(
    audio: Blob,
    onSourceStart?: (timestampMs: number, durationMs: number) => void,
    diagnostics?: AudioPlaybackDiagnostics,
  ): Promise<void> {
    const audioSourceId = `audio-source-${this.nextAudioSourceId++}`;
    diagnosticLog('audio_decode_start', {
      ...playbackDiagnosticFields(diagnostics),
      audio_source_id: audioSourceId,
      audio_blob_id: diagnostics?.audioBlobId ?? identifyAudioBlob(audio),
      audio_bytes: audio.size,
      active_audio_source_id: this.source ? 'present' : null,
    });
    this.unlock();
    if (this.disposed || !this.context) throw new Error('Web Audio is unavailable');
    const context = this.context;
    if (context.state === 'suspended') await context.resume();
    const buffer = await context.decodeAudioData(await audio.arrayBuffer());
    if (this.disposed || this.context !== context) {
      diagnosticLog('audio_decode_discarded', {
        ...playbackDiagnosticFields(diagnostics),
        audio_source_id: audioSourceId,
        audio_blob_id: diagnostics?.audioBlobId ?? identifyAudioBlob(audio),
        reason: 'player_disposed_before_source_start',
      });
      throw new Error('Audio playback was cancelled');
    }
    const source = context.createBufferSource();
    this.source = source;
    source.buffer = buffer;
    source.connect(this.output(context));
    await new Promise<void>((resolve, reject) => {
      source.onended = () => {
        if (this.source === source) this.source = null;
        diagnosticLog('audio_source_ended', {
          ...playbackDiagnosticFields(diagnostics),
          audio_source_id: audioSourceId,
          audio_blob_id: diagnostics?.audioBlobId ?? identifyAudioBlob(audio),
          ended_at_ms: performance.now(),
        });
        resolve();
      };
      try {
        source.start();
        this.sourceStartedAtSeconds = context.currentTime;
        if (this.analyser) setVoiceLevelReader(this.readLevel);
        diagnosticLog('audio_source_started_in_browser', {
          ...playbackDiagnosticFields(diagnostics),
          audio_source_id: audioSourceId,
          audio_blob_id: diagnostics?.audioBlobId ?? identifyAudioBlob(audio),
          started_at_ms: performance.now(),
          duration_ms: (buffer.duration || 0) * 1000,
          context_state: context.state,
        });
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

  // Where a voice source plays into: the level analyser when the browser has one, else the speakers.
  private output(context: AudioContext): AudioNode {
    if (typeof context.createAnalyser !== 'function') return context.destination;
    if (!this.analyser) {
      this.analyser = context.createAnalyser();
      this.analyser.fftSize = 1024;
      this.analyser.connect(context.destination);
      this.samples = new Float32Array(this.analyser.fftSize);
    }
    return this.analyser;
  }

  close(): void {
    this.disposed = true;
    clearVoiceLevelReader(this.readLevel);
    this.analyser = null;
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
  responseId: string,
  isActiveResponse: () => boolean,
): Promise<SynthesizedSpeech> {
  const requestId = globalThis.crypto?.randomUUID?.() ?? `tts-request-${Date.now()}-${nextDiagnosticRequestId++}`;
  diagnosticLog('tts_request_sent', {
    response_id: responseId,
    turn_id: turnId,
    chunk_index: chunkId,
    request_id: requestId,
    active_response_id: isActiveResponse() ? responseId : null,
    endpoint: '/api/v1/speech/tts',
    text,
  });
  const response = await send('/api/v1/speech/tts', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'audio/wav',
      'X-Turn-Id': turnId || 'unknown',
      'X-Chunk-Id': String(chunkId),
      'X-Request-Id': requestId,
    },
    body: JSON.stringify({ text, speed }),
  });
  const audio = await response.blob();
  const audioBlobId = identifyAudioBlob(audio);
  const audioSha256 = await sha256Blob(audio);
  const backendAudioSha256 = response.headers.get('X-Audio-Sha256');
  const echoedRequestId = response.headers.get('X-Request-Id');
  diagnosticLog('tts_response_received', {
    response_id: responseId,
    turn_id: turnId,
    chunk_index: chunkId,
    request_id: requestId,
    echoed_request_id: echoedRequestId,
    http_status: response.status,
    active_response_id: isActiveResponse() ? responseId : null,
    response_received_after_cancel: !isActiveResponse(),
    content_type: response.headers.get('Content-Type'),
    audio_bytes: audio.size,
    audio_blob_id: audioBlobId,
    audio_sha256: audioSha256,
    backend_audio_sha256: backendAudioSha256,
    audio_hash_matches_backend:
      audioSha256 && backendAudioSha256 ? audioSha256 === backendAudioSha256 : undefined,
  });
  const encodedSegments = response.headers.get('X-Speech-Segments');
  let segments: SpeechSegment[] | undefined;
  if (encodedSegments) {
    try {
      segments = JSON.parse(decodeURIComponent(encodedSegments)) as SpeechSegment[];
    } catch {
      segments = undefined;
    }
  }
  return {
    audio,
    segments,
    requestId,
    audioBlobId,
    audioSha256,
    backendAudioSha256,
  };
}

function normalizeWhitespace(text: string): string {
  return text.replace(/\r\n?/g, '\n').replace(/[^\S\n]+/g, ' ');
}

const TABLE_DIVIDER_LINE_RE =
  /^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$|^\s*\|(?:\s*:?-{2,}:?\s*\|)+\s*$/;
const TABLE_DIVIDER_INLINE_RE = /\|(?:\s*:?-{2,}:?\s*\|)+/g;
// Inline math as Markdown reads it: no space just inside the dollars, so prices in a table row
// ("| Pen | $5 | $6 |") are not one formula across the cell border (review of #55).
const MATH_SPAN_RE = /(\$\$[\s\S]*?\$\$|\$(?=\S)[^$\n]*?(?<=\S)\$)/g;

function hasNonMathPipe(text: string): boolean {
  return text.includes('|') && text.replace(MATH_SPAN_RE, '').includes('|');
}

function cleanTableChunkText(text: string): string {
  if (!text.includes('|')) return text;
  const mathSpans: string[] = [];
  const masked = text.replace(MATH_SPAN_RE, (match) => {
    const token = `\u0000MATH${mathSpans.length}\u0000`;
    mathSpans.push(match);
    return token;
  });
  if (!masked.includes('|')) return text;

  const lines = masked.split('\n');
  const isDivider = (index: number) => TABLE_DIVIDER_LINE_RE.test(lines[index] ?? '');
  // A table row: next to a divider row, or pipes at both ends and cell breaks inside spaced the
  // same on both sides ("| A | B |", "|3|4|"). Not "the value |x| is 2", "A || B" (review of
  // #55) or a line of absolute values such as "|−5| = |5|" (review of bacccb3). Each line is
  // judged alone, so a row streamed without its divider is still a row.
  const rows = new Set<number>();
  lines.forEach((line, index) => {
    if (isDivider(index) || !line.includes('|')) return;
    if (isDivider(index - 1) || isDivider(index + 1) || isBoundedRow(line.trim())) rows.add(index);
  });
  const cleaned = lines
    .map((rawLine, index) => {
      if (isDivider(index)) return '';
      if (!rows.has(index)) return rawLine;
      let line = rawLine.replace(TABLE_DIVIDER_INLINE_RE, ' ');
      line = line.replace(/([.?!,:;])?\s*\|\s+\|\s*/g, (_, punct: string | undefined) => `${punct ?? '.'} `);
      const hadTrailingPipe = /\|\s*$/.test(line);
      line = line.replace(/^\s*\|\s*|\s*\|\s*$/g, '');
      line = line.replace(/\s*\|\s*/g, ', ').replace(/\s+,/g, ',').trim();
      if (line && hadTrailingPipe && !/[.?!,:;]$/.test(line)) {
        line += '.';
      }
      return line;
    })
    .filter((line) => line !== '')
    .join(' ');

  let restored = cleaned;
  for (let i = 0; i < mathSpans.length; i += 1) {
    restored = restored.replace(`\u0000MATH${i}\u0000`, () => mathSpans[i] ?? '');
  }
  return restored ? `${restored} ` : '';
}

/** Pipes at both ends, and every pipe inside spaced alike on its two sides. */
function isBoundedRow(line: string): boolean {
  if (line.length < 3 || !line.startsWith('|') || !line.endsWith('|')) return false;
  const inner = line.slice(1, -1);
  let breaks = 0;
  for (let i = 0; i < inner.length; i += 1) {
    if (inner[i] !== '|') continue;
    breaks += 1;
    if ((inner[i - 1] === ' ') !== (inner[i + 1] === ' ')) return false;
  }
  return breaks > 0;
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
