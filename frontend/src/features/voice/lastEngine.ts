import type { SpeechEngine } from './onDeviceSpeech';

/** The engine the latest dictation on this page went to, for the developer's speech panel. */
export interface EngineUse {
  engine: SpeechEngine;
  reason: string;
  /** The backend's model, once it has said which one is listening. */
  model?: string;
}

let latest: EngineUse | null = null;
const listeners = new Set<() => void>();

export function recordEngine(engine: SpeechEngine, reason: string): void {
  latest = { engine, reason };
  listeners.forEach((listener) => listener());
}

export function recordEngineModel(model: string): void {
  if (!latest) return;
  latest = { ...latest, model };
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
