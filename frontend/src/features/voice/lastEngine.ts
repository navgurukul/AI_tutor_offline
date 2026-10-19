import type { SpeechEngine } from './onDeviceSpeech';

/** The engine the latest dictation on this page went to, for the developer's speech panel. */
export interface EngineUse {
  engine: SpeechEngine;
  reason: string;
}

let latest: EngineUse | null = null;
const listeners = new Set<() => void>();

export function recordEngine(engine: SpeechEngine, reason: string): void {
  latest = { engine, reason };
  listeners.forEach((listener) => listener());
}

export function latestEngine(): EngineUse | null {
  return latest;
}

/** For useSyncExternalStore. */
export function subscribeEngine(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
