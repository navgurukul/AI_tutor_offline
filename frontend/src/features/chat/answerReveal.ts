/** Reveals received deltas on separate frames without delaying the event stream. */
export class AnswerReveal {
  private pending: Array<{ text: string; provisional: boolean }> = [];
  private frame: number | null = null;
  private lastRevealAt: number | null = null;
  private waiters: Array<() => void> = [];

  constructor(
    private readonly show: (text: string, provisional: boolean) => void,
    private readonly signal: AbortSignal,
    private intervalMs = 0,
  ) {
    this.setIntervalMs(intervalMs);
    signal.addEventListener('abort', this.clear);
    document.addEventListener('visibilitychange', this.onVisibilityChange);
  }

  setIntervalMs(intervalMs: number): void {
    if (!Number.isFinite(intervalMs) || intervalMs < 0) {
      throw new RangeError('Reveal interval must be a non-negative number of milliseconds');
    }
    this.intervalMs = intervalMs;
  }

  push(text: string, provisional = false): void {
    if (!text || this.signal.aborted) return;
    this.pending.push({ text, provisional });
    if (document.visibilityState === 'hidden') {
      this.showPending();
    } else if (this.frame === null) {
      this.frame = requestAnimationFrame(this.revealNext);
    }
  }

  verifyProvisional(): void {
    for (const item of this.pending) item.provisional = false;
  }

  finish(): Promise<void> {
    if (!this.pending.length) return Promise.resolve();
    return new Promise((resolve) => this.waiters.push(resolve));
  }

  clear = (): void => {
    if (this.frame !== null) cancelAnimationFrame(this.frame);
    this.frame = null;
    this.lastRevealAt = null;
    this.pending = [];
    this.settle();
  };

  dispose(): void {
    this.clear();
    this.signal.removeEventListener('abort', this.clear);
    document.removeEventListener('visibilitychange', this.onVisibilityChange);
  }

  private revealNext = (timestamp: number): void => {
    this.frame = null;
    if (this.lastRevealAt !== null && timestamp - this.lastRevealAt < this.intervalMs) {
      this.frame = requestAnimationFrame(this.revealNext);
      return;
    }
    const item = this.pending.shift();
    if (item !== undefined) {
      this.lastRevealAt = timestamp;
      this.show(item.text, item.provisional);
    }
    if (this.pending.length) this.frame = requestAnimationFrame(this.revealNext);
    else this.settle();
  };

  private onVisibilityChange = (): void => {
    if (document.visibilityState === 'hidden') this.showPending();
  };

  private showPending(): void {
    if (this.frame !== null) cancelAnimationFrame(this.frame);
    this.frame = null;
    this.lastRevealAt = null;
    const pending = this.pending;
    this.pending = [];
    let text = '';
    let provisional = pending[0]?.provisional ?? false;
    for (const item of pending) {
      if (item.provisional !== provisional) {
        this.show(text, provisional);
        text = '';
        provisional = item.provisional;
      }
      text += item.text;
    }
    if (text) this.show(text, provisional);
    this.settle();
  }

  private settle(): void {
    for (const resolve of this.waiters.splice(0)) resolve();
  }
}
