/**
 * Standardized Text-to-Speech (TTS) helper.
 * Uses the exact same backend TTS API (/api/v1/speech/tts) and Web Audio playback
 * as the /chat page (Piper Indian English neural voice), ensuring 100% voice parity
 * across /chat, /profiles, and /new-profile.
 */

import { send } from '../../api/http';

export interface SpeakOptions {
  rate?: number;
  onStart?: () => void;
  onEnd?: () => void;
  onError?: (err: unknown) => void;
}

export class SharedAudioPlayer {
  private context: AudioContext | null = null;
  private currentSource: AudioBufferSourceNode | null = null;
  private currentAbortController: AbortController | null = null;
  private bufferCache = new Map<string, AudioBuffer>();

  getContext(): AudioContext | null {
    if (typeof window === 'undefined') return null;
    const AudioContextClass =
      window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioContextClass) return null;
    if (!this.context) {
      this.context = new AudioContextClass();
    }
    if (this.context.state === 'suspended') {
      void this.context.resume().catch(() => undefined);
    }
    return this.context;
  }

  unlock(): void {
    const ctx = this.getContext();
    if (ctx && ctx.state === 'suspended') {
      void ctx.resume().catch(() => undefined);
    }
  }

  stop(): void {
    if (this.currentAbortController) {
      this.currentAbortController.abort();
      this.currentAbortController = null;
    }
    if (this.currentSource) {
      try {
        this.currentSource.stop();
      } catch {
        // already stopped
      }
      this.currentSource = null;
    }
  }

  cacheBuffer(key: string, buffer: AudioBuffer): void {
    if (this.bufferCache.size > 60) {
      const first = this.bufferCache.keys().next().value;
      if (first) this.bufferCache.delete(first);
    }
    this.bufferCache.set(key, buffer);
  }

  hasCachedBuffer(key: string): boolean {
    return this.bufferCache.has(key);
  }

  clearCache(): void {
    this.bufferCache.clear();
  }

  async speak(text: string, options: SpeakOptions = {}): Promise<void> {
    const cleanText = text.trim();
    if (!cleanText) {
      options.onEnd?.();
      return;
    }

    // Stop any in-progress speech or fetch before starting new one
    this.stop();

    const speed = options.rate ?? 1.0;
    const cacheKey = `${speed}:${cleanText}`;
    const ctx = this.getContext();
    if (!ctx) {
      options.onError?.(new Error('Web Audio is unavailable'));
      options.onEnd?.();
      return;
    }

    try {
      let audioBuffer = this.bufferCache.get(cacheKey);

      if (!audioBuffer) {
        const controller = new AbortController();
        this.currentAbortController = controller;

        const response = await send('/api/v1/speech/tts', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Accept: 'audio/wav',
          },
          body: JSON.stringify({ text: cleanText, speed }),
          signal: controller.signal,
        });

        const blob = await response.blob();
        if (controller.signal.aborted) return;

        const arrayBuffer = await blob.arrayBuffer();
        if (controller.signal.aborted) return;

        audioBuffer = await ctx.decodeAudioData(arrayBuffer);
        this.cacheBuffer(cacheKey, audioBuffer);
      }

      // Check if cancelled while decoding
      if (this.currentAbortController?.signal.aborted) return;

      // Stop any active source
      if (this.currentSource) {
        try {
          this.currentSource.stop();
        } catch {
          // ignore
        }
        this.currentSource = null;
      }

      const source = ctx.createBufferSource();
      this.currentSource = source;
      source.buffer = audioBuffer;
      source.connect(ctx.destination);

      await new Promise<void>((resolve, reject) => {
        source.onended = () => {
          if (this.currentSource === source) {
            this.currentSource = null;
          }
          options.onEnd?.();
          resolve();
        };

        try {
          source.start();
          options.onStart?.();
        } catch (error) {
          if (this.currentSource === source) {
            this.currentSource = null;
          }
          reject(error);
        }
      });
    } catch (err: unknown) {
      if ((err as { name?: string })?.name === 'AbortError') {
        // Normal cancellation; do not treat as error
        return;
      }
      console.warn('TTS playback failed:', err);
      options.onError?.(err);
      options.onEnd?.();
    }
  }
}

export const sharedAudioPlayer = new SharedAudioPlayer();

/**
 * Common prompt phrases on profile screens to prefetch for instantaneous playback.
 */
export const COMMON_PROMPTS = [
  'Who’s learning today?',
  'Choose your avatar.',
  'Pick a name. This is what I will call you.',
  'Pick your class.',
];

/**
 * Pre-fetches and pre-decodes audio for common profile prompts so they play with zero delay.
 */
export function prefetchPrompts(prompts = COMMON_PROMPTS): void {
  if (typeof window === 'undefined') return;
  for (const text of prompts) {
    const key = `1:${text.trim()}`;
    if (sharedAudioPlayer.hasCachedBuffer(key)) continue;

    send('/api/v1/speech/tts', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'audio/wav',
      },
      body: JSON.stringify({ text: text.trim(), speed: 1.0 }),
    })
      .then((res) => res.blob())
      .then(async (blob) => {
        const ctx = sharedAudioPlayer.getContext();
        if (ctx) {
          const buffer = await ctx.decodeAudioData(await blob.arrayBuffer());
          sharedAudioPlayer.cacheBuffer(key, buffer);
        }
      })
      .catch(() => undefined);
  }
}

/**
 * Standard speakText function: speaks text via the backend Piper TTS API and Web Audio player.
 */
export async function speakText(text: string, options: SpeakOptions = {}): Promise<void> {
  return sharedAudioPlayer.speak(text, options);
}

/**
 * Stops any current speech playback or pending speech request.
 */
export function cancelSpeech(): void {
  sharedAudioPlayer.stop();
}

/**
 * Unlocks the Web Audio context from a user gesture.
 */
export function unlockAudio(): void {
  sharedAudioPlayer.unlock();
}
