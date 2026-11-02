/**
 * WebSocket client helper for real-time streams (e.g. speech STT stream).
 */

export interface WebSocketOptions {
  onOpen?: () => void;
  onMessage?: (data: unknown) => void;
  onError?: (event: Event) => void;
  onClose?: (event: CloseEvent) => void;
}

export class WebSocketClient {
  private ws: WebSocket | null = null;
  private url: string;
  private options: WebSocketOptions;

  constructor(path: string, options: WebSocketOptions = {}) {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const host = window.location.host;
    this.url = path.startsWith('ws') ? path : `${protocol}//${host}${path}`;
    this.options = options;
  }

  connect(): void {
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
      return;
    }

    this.ws = new WebSocket(this.url);

    this.ws.onopen = () => {
      this.options.onOpen?.();
    };

    this.ws.onmessage = (event) => {
      try {
        const parsed = JSON.parse(event.data);
        this.options.onMessage?.(parsed);
      } catch {
        this.options.onMessage?.(event.data);
      }
    };

    this.ws.onerror = (event) => {
      this.options.onError?.(event);
    };

    this.ws.onclose = (event) => {
      this.options.onClose?.(event);
    };
  }

  send(data: unknown): void {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
      throw new Error('WebSocket is not open');
    }
    const message = typeof data === 'string' ? data : JSON.stringify(data);
    this.ws.send(message);
  }

  close(): void {
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
  }

  get isConnected(): boolean {
    return this.ws !== null && this.ws.readyState === WebSocket.OPEN;
  }
}

export function createWebSocket(path: string, options?: WebSocketOptions): WebSocketClient {
  const client = new WebSocketClient(path, options);
  client.connect();
  return client;
}

/* =======================================================================
 * STT (Speech-to-Text) stream connection and message parsing
 * ======================================================================= */

export type SttReadyMessage = { type: 'ready'; model: string; sample_rate: number };
export type SttSpeechStartedMessage = { type: 'speech_started'; at_ms: number };
export type SttPartialMessage = { type: 'partial'; text: string };
export type SttFinalMessage = {
  type: 'final';
  text: string;
  reason: 'silence' | 'stop' | 'max_length';
  duration_ms: number;
  decode_ms: number;
};
export type SttErrorMessage = { type: 'error'; code: string; detail: string };
export type SttMessage =
  | SttReadyMessage
  | SttSpeechStartedMessage
  | SttPartialMessage
  | SttFinalMessage
  | SttErrorMessage;
export type SttLanguage = 'en-IN' | 'hi-IN';
export type SttStartMessage = { type: 'start'; sample_rate: 16000; language: SttLanguage };
export type SttStopMessage = { type: 'stop' };

export interface SttConnection {
  readonly readyState: number;
  readonly bufferedAmount: number;
  sendAudio(frame: ArrayBuffer): boolean;
  stop(): void;
  close(): void;
}

const STT_STREAM_PATH = '/api/v1/speech/stt/stream';
const CONNECT_TIMEOUT_MS = 10_000;
// The backend may load the model first, when the last dictation was in the other language. That can
// take seconds on a slow laptop, and until then there is nothing to dictate with.
const READY_TIMEOUT_MS = 30_000;

export function sttStreamUrl(origin: string = window.location.origin): string {
  const url = new URL(STT_STREAM_PATH, origin);
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
  return url.toString();
}

export async function connectSttStream(
  onMessage: (message: SttMessage) => void,
  signal?: AbortSignal,
  language: SttLanguage = 'en-IN',
): Promise<SttConnection> {
  if (signal?.aborted) throw abortError();
  const socket = new WebSocket(sttStreamUrl());
  socket.binaryType = 'arraybuffer';
  let closeRequested = false;
  let completed = false;
  let closed = false;
  const onAbort = () => close();
  const close = () => {
    closeRequested = true;
    signal?.removeEventListener('abort', onAbort);
    if (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING) {
      socket.close();
    }
  };
  signal?.addEventListener('abort', onAbort, { once: true });

  const waitForEvent = (eventName: 'open' | 'ready'): Promise<void> =>
    new Promise<void>((resolve, reject) => {
      const timeoutMs = eventName === 'open' ? CONNECT_TIMEOUT_MS : READY_TIMEOUT_MS;
      const timeoutMessage = eventName === 'open'
        ? 'Tutor API connection timed out.'
        : 'Speech service did not become ready.';
      const timeout = window.setTimeout(() => {
        cleanup();
        reject(new Error(timeoutMessage));
      }, timeoutMs);
      const onOpen = () => { cleanup(); resolve(); };
      const onError = () => { cleanup(); reject(new Error('Could not connect to the speech service.')); };
      const onClose = () => { cleanup(); reject(new Error('Could not connect to the speech service.')); };
      let onAbort: (() => void) | undefined;
      const onReadyMessage = (event: MessageEvent<string>) => {
        try {
          const message = parseSttMessage(event.data);
          if (message.type === 'ready') {
            cleanup();
            onMessage(message);
            resolve();
          } else if (message.type === 'error') {
            completed = true;
            cleanup();
            reject(new Error(message.detail));
          }
        } catch (cause) {
          cleanup();
          reject(cause);
        }
      };
      const cleanup = () => {
        window.clearTimeout(timeout);
        if (onAbort) signal?.removeEventListener('abort', onAbort);
        socket.removeEventListener('open', onOpen);
        socket.removeEventListener('error', onError);
        socket.removeEventListener('close', onClose);
        socket.removeEventListener('message', onReadyMessage);
      };
      if (eventName === 'open') socket.addEventListener('open', onOpen, { once: true });
      else socket.addEventListener('message', onReadyMessage);
      socket.addEventListener('error', onError, { once: true });
      socket.addEventListener('close', onClose, { once: true });
      onAbort = () => { cleanup(); reject(abortError()); };
      signal?.addEventListener('abort', onAbort, { once: true });
      if (signal?.aborted) onAbort();
    });

  const onMessageEvent = (event: MessageEvent<string>) => {
    try {
      const message = parseSttMessage(event.data);
      if (message.type === 'ready') return;
      if (message.type === 'final' || message.type === 'error') completed = true;
      onMessage(message);
    } catch {
      completed = true;
      onMessage({ type: 'error', code: 'STT_BAD_EVENT', detail: 'Speech service sent an invalid event.' });
      close();
    }
  };
  const onSocketError = () => {
    if (closed || closeRequested || completed) return;
    completed = true;
    onMessage({ type: 'error', code: 'STT_DISCONNECTED', detail: 'Speech connection failed before a transcript was received.' });
    close();
  };
  const onSocketClose = () => {
    closed = true;
    signal?.removeEventListener('abort', onAbort);
    if (!completed && !closeRequested) {
      completed = true;
      onMessage({ type: 'error', code: 'STT_DISCONNECTED', detail: 'Speech connection closed before a transcript was received.' });
    }
  };
  socket.addEventListener('message', onMessageEvent);
  socket.addEventListener('error', onSocketError);
  socket.addEventListener('close', onSocketClose, { once: true });

  try {
    await waitForEvent('open');
    const startMessage: SttStartMessage = { type: 'start', sample_rate: 16000, language };
    const ready = waitForEvent('ready');
    socket.send(JSON.stringify(startMessage));
    await ready;
  } catch (cause) {
    close();
    throw cause;
  }

  return {
    get readyState() { return socket.readyState; },
    get bufferedAmount() { return socket.bufferedAmount; },
    sendAudio: (frame) => {
      if (socket.readyState !== WebSocket.OPEN) return false;
      socket.send(frame);
      return true;
    },
    stop: () => {
      if (socket.readyState !== WebSocket.OPEN) return;
      const stopMessage: SttStopMessage = { type: 'stop' };
      socket.send(JSON.stringify(stopMessage));
    },
    close,
  };
}

function abortError(): DOMException {
  return new DOMException('Speech connection was cancelled.', 'AbortError');
}

export function parseSttMessage(data: string): SttMessage {
  let value: unknown;
  try {
    value = JSON.parse(data);
  } catch {
    throw new Error('Speech service sent an invalid event.');
  }
  if (typeof value !== 'object' || value === null || !('type' in value)) {
    throw new Error('Speech service sent an invalid event.');
  }
  const message = value as Record<string, unknown>;
  const string = (key: string) => typeof message[key] === 'string';
  const number = (key: string) => typeof message[key] === 'number';
  switch (message.type) {
    case 'ready':
      if (string('model') && number('sample_rate')) return message as SttReadyMessage;
      break;
    case 'speech_started':
      if (number('at_ms')) return message as SttSpeechStartedMessage;
      break;
    case 'partial':
      if (string('text')) return message as SttPartialMessage;
      break;
    case 'final':
      if (string('text') && ['silence', 'stop', 'max_length'].includes(String(message.reason)) && number('duration_ms') && number('decode_ms')) {
        return message as SttFinalMessage;
      }
      break;
    case 'error':
      if (string('code') && string('detail')) return message as SttErrorMessage;
      break;
  }
  throw new Error('Speech service sent an invalid event.');
}
