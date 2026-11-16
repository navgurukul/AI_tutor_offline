export type MessageListScrollTarget = 'answer-start' | 'bottom' | null;

interface ScrollUpdate {
  conversationChanged: boolean;
  messageCountChanged: boolean;
  layoutStateChanged: boolean;
  lastMessageRole?: 'student' | 'tutor';
  generating: boolean;
  userScrolledAway: boolean;
}

/** Choose a scroll target only for structural changes, never for streamed answer text. */
export function messageListScrollTarget(update: ScrollUpdate): MessageListScrollTarget {
  if (update.conversationChanged) return 'bottom';
  if (update.messageCountChanged && update.lastMessageRole === 'student') return 'bottom';
  if (update.messageCountChanged && update.generating && update.lastMessageRole === 'tutor') {
    return update.userScrolledAway ? null : 'answer-start';
  }
  if (update.layoutStateChanged) return update.userScrolledAway ? null : 'bottom';
  return null;
}

export interface SpokenWordScrollMetrics {
  containerTop: number;
  containerHeight: number;
  wordTop: number;
  wordHeight: number;
}

export interface SpokenWordScrollResult {
  shouldScroll: boolean;
  scrollDelta: number;
}

/** Decide whether the active word is outside the comfortable reading band. */
export function spokenWordScrollResult(metrics: SpokenWordScrollMetrics): SpokenWordScrollResult {
  const upper = metrics.containerTop + metrics.containerHeight * 0.2;
  const lower = metrics.containerTop + metrics.containerHeight * 0.75;
  const wordTop = metrics.wordTop;
  const wordBottom = wordTop + metrics.wordHeight;
  if (wordTop >= upper && wordBottom <= lower) {
    return { shouldScroll: false, scrollDelta: 0 };
  }

  const targetCenter = metrics.containerTop + metrics.containerHeight * 0.38;
  const wordCenter = wordTop + metrics.wordHeight / 2;
  return { shouldScroll: true, scrollDelta: wordCenter - targetCenter };
}

export const clamp = (value: number, minimum: number, maximum: number): number =>
  Math.max(minimum, Math.min(maximum, value));

export function ttsScrollDuration(distance: number): number {
  return clamp(Math.abs(distance) * 1.2, 180, 520);
}

export function shouldUpdateTtsScroll(currentTarget: number | null, nextTarget: number, deadband = 16): boolean {
  return currentTarget === null || Math.abs(currentTarget - nextTarget) >= deadband;
}

export interface TtsScrollAnimationOptions {
  requestFrame?: (callback: FrameRequestCallback) => number;
  cancelFrame?: (id: number) => void;
  now?: () => number;
}

/** A single RAF scroll animation whose target can be updated without starting another. */
export class TtsScrollAnimator {
  private frame: number | null = null;
  private container: HTMLElement | null = null;
  private from = 0;
  private target = 0;
  private startedAt = 0;
  private duration = 0;
  private readonly requestFrame: (callback: FrameRequestCallback) => number;
  private readonly cancelFrame: (id: number) => void;
  private readonly now: () => number;

  constructor(options: TtsScrollAnimationOptions = {}) {
    this.requestFrame = options.requestFrame ?? ((callback) => window.requestAnimationFrame(callback));
    this.cancelFrame = options.cancelFrame ?? ((id) => window.cancelAnimationFrame(id));
    this.now = options.now ?? (() => performance.now());
  }

  moveTo(container: HTMLElement, target: number, reducedMotion = false): void {
    const clampedTarget = clamp(target, 0, Math.max(0, container.scrollHeight - container.clientHeight));
    if (reducedMotion) {
      this.cancel();
      container.scrollTop = clampedTarget;
      return;
    }
    if (this.container !== container) this.cancel();
    this.container = container;
    if (this.frame !== null) {
      this.from = container.scrollTop;
      this.target = clampedTarget;
      this.startedAt = this.now();
      this.duration = ttsScrollDuration(this.target - this.from);
      return;
    }
    this.from = container.scrollTop;
    this.target = clampedTarget;
    this.startedAt = this.now();
    this.duration = ttsScrollDuration(this.target - this.from);
    this.frame = this.requestFrame(this.tick);
  }

  cancel(): void {
    if (this.frame !== null) this.cancelFrame(this.frame);
    this.frame = null;
    this.container = null;
  }

  isAnimating(): boolean {
    return this.frame !== null;
  }

  private tick = (timestamp: number) => {
    const container = this.container;
    if (!container) {
      this.frame = null;
      return;
    }
    const elapsed = Math.max(0, timestamp - this.startedAt);
    const progress = Math.min(1, elapsed / this.duration);
    const eased = 1 - Math.pow(1 - progress, 3);
    container.scrollTop = this.from + (this.target - this.from) * eased;
    if (progress < 1) {
      this.frame = this.requestFrame(this.tick);
    } else {
      this.frame = null;
      this.container = null;
    }
  };
}
