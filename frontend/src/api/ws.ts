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
