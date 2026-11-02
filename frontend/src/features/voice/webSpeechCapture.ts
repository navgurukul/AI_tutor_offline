import type { MicCapture, SttMessage } from './micCapture';
import { ON_DEVICE_LANG, onDeviceRecognition, type RecognitionConstructor } from './onDeviceSpeech';

/*
 * One dictation through Chrome's on-device recognizer, which keeps the audio on the laptop. It sends
 * useTranscriber the same messages as the Sherpa capture: partial text while the student speaks and
 * one final at the end. A pause does not end it: it ends when the student taps again, after
 * END_SILENCE_MS without new words, or at MAX_DICTATION_MS, the longest question Sherpa takes.
 */

// A dictation Web Speech could not finish. The detail is the browser's error name; useTranscriber
// carries on with Sherpa.
export const WEB_SPEECH_FAILED = 'WEB_SPEECH_FAILED';

const END_SILENCE_MS = 10_000;
// Sherpa's speech_to_text.max_utterance_s.
const MAX_DICTATION_MS = 30_000;
// Chrome starts within a second once the microphone is allowed.
const START_TIMEOUT_MS = 5_000;
// Chrome ends a session by itself after a long pause; the dictation goes on in a new one.
const RESTART_DELAY_MS = 250;
// After stop(), Chrome delivers its last words and then `end`; this long at most.
const STOP_TIMEOUT_MS = 2_000;

type FinalReason = 'stop' | 'silence' | 'max_length';

/** Web Speech would not start. The reason is the browser's error name, or one of this module's. */
export class WebSpeechUnavailable extends Error {
  constructor(readonly reason: string) {
    super(`On-device Web Speech did not start (${reason}).`);
    this.name = 'WebSpeechUnavailable';
  }
}

export interface WebSpeechCaptureOptions {
  Recognition?: RecognitionConstructor | null;
  /** The language to listen for, whose pack must be installed. */
  lang?: string;
  /** Tells a slow start that is a fault from Chrome waiting on its microphone prompt. */
  micPermission?: () => Promise<PermissionState | null>;
  endSilenceMs?: number;
  maxDictationMs?: number;
  now?: () => number;
}

export function openWebSpeechCapture(
  onMessage: (message: SttMessage) => void,
  signal?: AbortSignal,
  options: WebSpeechCaptureOptions = {},
): Promise<MicCapture> {
  const Recognition = options.Recognition === undefined ? onDeviceRecognition() : options.Recognition;
  if (!Recognition) return Promise.reject(new WebSpeechUnavailable('unsupported'));
  if (signal?.aborted) return Promise.reject(abortError());
  const endSilenceMs = options.endSilenceMs ?? END_SILENCE_MS;
  const maxDictationMs = options.maxDictationMs ?? MAX_DICTATION_MS;
  const now = options.now ?? (() => performance.now());
  const micPermission = options.micPermission ?? queryMicPermission;

  const recognition = new Recognition();
  recognition.lang = options.lang ?? ON_DEVICE_LANG;
  recognition.processLocally = true;
  recognition.continuous = true;
  recognition.interimResults = true;
  recognition.maxAlternatives = 1;
  // Chrome capitalises and punctuates on-device text only when asked to.
  if ('unspokenPunctuation' in recognition) recognition.unspokenPunctuation = true;
  // A recognizer that did not take processLocally would send the audio to a server.
  if (recognition.processLocally !== true) return Promise.reject(new WebSpeechUnavailable('unsupported'));

  const openedAt = now();
  let committed = ''; // the words of the sessions Chrome has already ended
  let session = ''; // the words of the current one
  let started = false;
  let running = false;
  let finished = false;
  let ending: FinalReason | null = null;
  let endingAt = 0;
  const timers = new Set<ReturnType<typeof setTimeout>>();
  let silenceTimer: ReturnType<typeof setTimeout> | undefined;

  const later = (callback: () => void, ms: number) => {
    const timer = setTimeout(() => {
      timers.delete(timer);
      callback();
    }, ms);
    timers.add(timer);
    return timer;
  };
  const text = () => joinWords(committed, session);

  return new Promise<MicCapture>((resolve, reject) => {
    const release = () => {
      finished = true;
      timers.forEach((timer) => clearTimeout(timer));
      timers.clear();
      signal?.removeEventListener('abort', onAbort);
      recognition.onstart = null;
      recognition.onresult = null;
      recognition.onerror = null;
      recognition.onend = null;
    };
    const abortRecognition = () => {
      try {
        recognition.abort();
      } catch {
        // Already ended.
      }
    };
    const finish = (reason: FinalReason) => {
      if (finished) return;
      release();
      // Chrome may still hold the microphone: a session that never ended after stop(), or a
      // restart that has not begun yet. Nothing may keep listening once the final is sent.
      abortRecognition();
      onMessage({
        type: 'final',
        text: text(),
        reason,
        duration_ms: Math.round(now() - openedAt),
        // The wait for the last words once listening stopped, as Sherpa reports its last decode.
        decode_ms: Math.round(now() - endingAt),
      });
    };
    const fail = (reason: string) => {
      if (finished) return;
      release();
      abortRecognition();
      if (started) onMessage({ type: 'error', code: WEB_SPEECH_FAILED, detail: reason });
      else reject(new WebSpeechUnavailable(reason));
    };
    const end = (reason: FinalReason) => {
      if (finished || ending) return;
      ending = reason;
      endingAt = now();
      // Between two sessions: nothing more can arrive.
      if (!running) {
        finish(reason);
        return;
      }
      later(() => finish(reason), STOP_TIMEOUT_MS);
      try {
        recognition.stop();
      } catch {
        finish(reason);
      }
    };
    const close = () => {
      if (finished) return;
      release();
      abortRecognition();
    };
    const onAbort = () => {
      if (started) {
        close();
        return;
      }
      release();
      abortRecognition();
      reject(abortError());
    };
    const countSilenceFromNow = () => {
      if (silenceTimer !== undefined) {
        clearTimeout(silenceTimer);
        timers.delete(silenceTimer);
      }
      silenceTimer = later(() => end('silence'), endSilenceMs);
    };

    recognition.onstart = () => {
      running = true;
      if (started) return;
      started = true;
      countSilenceFromNow();
      later(() => end('max_length'), maxDictationMs);
      resolve({ stop: () => end('stop'), close });
    };
    recognition.onresult = (event) => {
      let words = '';
      for (let index = 0; index < event.results.length; index += 1) {
        words = joinWords(words, event.results[index]?.[0]?.transcript ?? '');
      }
      // Only new words reset the silence limit.
      if (words === session) return;
      session = words;
      onMessage({ type: 'partial', text: text() });
      countSilenceFromNow();
    };
    recognition.onerror = (event) => {
      // Chrome ends the session next, and a new one listens on until the silence limit.
      if (event.error === 'no-speech') return;
      fail(event.error);
    };
    recognition.onend = () => {
      running = false;
      if (finished) return;
      committed = text();
      session = '';
      if (ending) {
        finish(ending);
        return;
      }
      if (!started) {
        fail('ended-before-start');
        return;
      }
      // Chrome ended the session by itself: keep what it heard and listen on.
      later(() => {
        if (finished || ending) return;
        try {
          recognition.start();
        } catch {
          fail('restart-failed');
        }
      }, RESTART_DELAY_MS);
    };

    signal?.addEventListener('abort', onAbort, { once: true });
    try {
      recognition.start();
    } catch {
      fail('start-failed');
      return;
    }
    // A slow start is a fault only once the microphone is allowed; until then Chrome may be waiting
    // for the student to answer its prompt.
    void micPermission().then((state) => {
      if (state !== 'granted' || started || finished) return;
      later(() => {
        if (!started) fail('start-timeout');
      }, START_TIMEOUT_MS);
    });
  });
}

async function queryMicPermission(): Promise<PermissionState | null> {
  try {
    return (await navigator.permissions.query({ name: 'microphone' })).state;
  } catch {
    return null;
  }
}

function joinWords(earlier: string, later: string): string {
  return [earlier.trim(), later.trim()].filter(Boolean).join(' ');
}

function abortError(): DOMException {
  return new DOMException('Speech recognition was cancelled.', 'AbortError');
}
