import { useCallback, useEffect, useRef, useState } from 'react';

import { cancelSpeech } from '../../shared/utils/ttsHelper';
import { recordEngine } from './lastEngine';
import { openMicCapture, type MicCapture, type SttMessage } from './micCapture';
import {
  HINDI_ON_DEVICE_LANG,
  hindiOnDeviceSpeech,
  onDeviceSpeech,
  type EngineChoice,
  type SpeechEngine,
} from './onDeviceSpeech';
import { openWebSpeechCapture, WEB_SPEECH_FAILED, WebSpeechUnavailable } from './webSpeechCapture';

export type TranscriberStatus = 'idle' | 'starting' | 'listening' | 'stopping';

export function combineTranscripts(accumulated: string, current: string): string {
  const acc = accumulated.trim();
  const cur = current.trim();
  if (!acc) return cur;
  if (!cur) return acc;
  return `${acc} ${cur}`;
}

type OnMessage = (message: SttMessage) => void;

/** What a dictation needs from the two engines; tests pass fakes. */
export interface DictationEngines {
  chooseEngine(): Promise<EngineChoice>;
  openWebSpeech(onMessage: OnMessage, signal?: AbortSignal): Promise<MicCapture>;
  openSherpa(onMessage: OnMessage, signal?: AbortSignal): Promise<MicCapture>;
  reportFailure(reason: string): void;
}

const browserEngines: DictationEngines = {
  chooseEngine: () => onDeviceSpeech.chooseEngine(),
  openWebSpeech: (onMessage, signal) => openWebSpeechCapture(onMessage, signal),
  openSherpa: (onMessage, signal) => openMicCapture(onMessage, signal),
  reportFailure: (reason) => onDeviceSpeech.reportFailure(reason),
};

// The backend hears Hindi with its own model, IndicConformer. If that is not on this laptop either,
// the backend says so, and the student is told to type. VITE_HINDI_STT=backend sends every Hindi
// dictation there, to hear what it does on a laptop that has Chrome's pack.
export const hindiEngines: DictationEngines = {
  chooseEngine: async () =>
    import.meta.env.VITE_HINDI_STT === 'backend'
      ? { engine: 'sherpa', reason: 'VITE_HINDI_STT=backend' }
      : hindiOnDeviceSpeech.chooseEngine(),
  openWebSpeech: (onMessage, signal) =>
    openWebSpeechCapture(onMessage, signal, { lang: HINDI_ON_DEVICE_LANG }),
  openSherpa: (onMessage, signal) =>
    openMicCapture(onMessage, signal, { lang: HINDI_ON_DEVICE_LANG }),
  reportFailure: (reason) => hindiOnDeviceSpeech.reportFailure(reason),
};

/** The engines for a dictation in this language: a BCP 47 tag, as the turn's language is. */
export function enginesFor(language: string): DictationEngines {
  return language.startsWith('hi') ? hindiEngines : browserEngines;
}

function logEngine(engine: SpeechEngine, reason: string): void {
  if (!import.meta.env.DEV) return;
  console.info('[STT] engine', { engine, reason });
  recordEngine(engine, reason);
}

/**
 * Opens a dictation: Chrome's on-device Web Speech when its language pack is ready, the backend's
 * Sherpa otherwise. When Web Speech will not start, Sherpa takes the same tap.
 */
export async function openDictation(
  onMessage: OnMessage,
  signal: AbortSignal,
  engines: DictationEngines = browserEngines,
): Promise<MicCapture> {
  const choice = await engines.chooseEngine();
  signal.throwIfAborted();
  if (choice.engine === 'webspeech') {
    try {
      const capture = await engines.openWebSpeech(onMessage, signal);
      logEngine('webspeech', choice.reason);
      return capture;
    } catch (cause) {
      if (!(cause instanceof WebSpeechUnavailable)) throw cause;
      engines.reportFailure(cause.reason);
      logEngine('sherpa', cause.message);
      return engines.openSherpa(onMessage, signal);
    }
  }
  logEngine('sherpa', choice.reason);
  return engines.openSherpa(onMessage, signal);
}

export function useTranscriber(onTranscript: (text: string) => void, language = 'en-IN') {
  const [status, setStatus] = useState<TranscriberStatus>('idle');
  const [error, setError] = useState('');
  const capture = useRef<MicCapture | null>(null);
  const startupAbort = useRef<AbortController | null>(null);
  const mounted = useRef(false);
  const generation = useRef(0);
  const userRequestedStop = useRef(false);
  const transcriptCallback = useRef(onTranscript);
  transcriptCallback.current = onTranscript;
  const languageRef = useRef(language);
  languageRef.current = language;

  const accumulatedTranscript = useRef('');
  // The words on screen, which Sherpa continues from when Web Speech fails mid-dictation.
  const shownTranscript = useRef('');
  const isStopping = useRef(false);
  const stopTimeoutRef = useRef<number | null>(null);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      generation.current += 1;
      startupAbort.current?.abort();
      startupAbort.current = null;
      if (stopTimeoutRef.current !== null) {
        window.clearTimeout(stopTimeoutRef.current);
        stopTimeoutRef.current = null;
      }
      capture.current?.close();
      capture.current = null;
    };
  }, []);

  const finishSession = useCallback(() => {
    // Anything the ended dictation still sends, such as a late final, is ignored.
    generation.current += 1;
    startupAbort.current?.abort();
    startupAbort.current = null;
    if (stopTimeoutRef.current !== null) {
      window.clearTimeout(stopTimeoutRef.current);
      stopTimeoutRef.current = null;
    }
    isStopping.current = false;
    capture.current?.close();
    capture.current = null;
    setStatus('idle');
  }, []);

  const stop = useCallback(() => {
    userRequestedStop.current = true;
    if (status === 'starting') {
      generation.current += 1;
      startupAbort.current?.abort();
      startupAbort.current = null;
      accumulatedTranscript.current = '';
      setStatus('idle');
      return;
    }
    if (status === 'listening') {
      setStatus('stopping');
      isStopping.current = true;
      capture.current?.stop();

      // Fallback safety timeout if the engine does not return its final in time. Web Speech sends
      // its final within 2 s of the tap. Canary decodes what was said since its last decode, which
      // takes seconds on a slow laptop; giving up sooner would keep the less accurate live text.
      stopTimeoutRef.current = window.setTimeout(() => {
        if (mounted.current && isStopping.current) {
          finishSession();
        }
      }, 5000);
    }
  }, [finishSession, status]);

  // Drops the capture without waiting for its final transcript, which would otherwise land late.
  const cancel = useCallback(() => {
    userRequestedStop.current = true;
    generation.current += 1;
    startupAbort.current?.abort();
    startupAbort.current = null;
    if (stopTimeoutRef.current !== null) {
      window.clearTimeout(stopTimeoutRef.current);
      stopTimeoutRef.current = null;
    }
    isStopping.current = false;
    accumulatedTranscript.current = '';
    capture.current?.close();
    capture.current = null;
    setStatus('idle');
  }, []);

  const start = useCallback(async () => {
    if (!mounted.current || status !== 'idle' || startupAbort.current || capture.current) return;
    cancelSpeech();
    if (typeof window !== 'undefined' && 'speechSynthesis' in window && window.speechSynthesis.speaking) {
      window.speechSynthesis.cancel();
    }
    if (typeof document !== 'undefined') {
      const audios = document.querySelectorAll('audio');
      audios.forEach((audio) => {
        try {
          audio.pause();
          audio.currentTime = 0;
        } catch {
          // ignore
        }
      });
    }

    userRequestedStop.current = false;
    setError('');
    setStatus('starting');
    accumulatedTranscript.current = '';
    shownTranscript.current = '';
    isStopping.current = false;
    const current = ++generation.current;
    const controller = new AbortController();
    startupAbort.current = controller;
    const live = () => mounted.current && generation.current === current;
    // A dictation keeps the language it began in, whatever the student switches to meanwhile.
    const engines = enginesFor(languageRef.current);

    const show = (text: string) => {
      shownTranscript.current = text;
      transcriptCallback.current(text);
    };

    // Web Speech failed mid-dictation: Sherpa listens on, after the words already on screen.
    const continueWithSherpa = async (reason: string) => {
      engines.reportFailure(reason);
      logEngine('sherpa', `Web Speech failed during dictation (${reason})`);
      capture.current?.close();
      capture.current = null;
      accumulatedTranscript.current = shownTranscript.current;
      if (isStopping.current) {
        finishSession();
        return;
      }
      try {
        const opened = await engines.openSherpa(onMessage);
        if (!live() || isStopping.current) {
          opened.close();
          if (live()) finishSession();
          return;
        }
        capture.current = opened;
      } catch (cause) {
        if (!live()) return;
        setError(cause instanceof Error ? cause.message : 'Could not start microphone capture.');
        finishSession();
      }
    };

    const onMessage = (message: SttMessage) => {
      if (!live()) return;
      if (message.type === 'partial') {
        show(combineTranscripts(accumulatedTranscript.current, message.text));
      } else if (message.type === 'final') {
        accumulatedTranscript.current = combineTranscripts(
          accumulatedTranscript.current,
          message.text,
        );
        show(accumulatedTranscript.current);

        // Either engine ends the dictation with its final: after a tap, or once it heard the
        // student stop (a pause for Sherpa, a long silence for Web Speech).
        finishSession();
      } else if (message.type === 'error') {
        if (message.code === WEB_SPEECH_FAILED) {
          void continueWithSherpa(message.detail);
          return;
        }
        setError(message.detail);
        finishSession();
      }
    };

    try {
      const opened = await openDictation(onMessage, controller.signal, engines);
      if (!live()) {
        opened.close();
        return;
      }
      startupAbort.current = null;
      capture.current = opened;
      setStatus('listening');
    } catch (cause) {
      if (!live()) return;
      startupAbort.current = null;
      if (!(cause instanceof DOMException && cause.name === 'AbortError')) {
        setError(cause instanceof Error ? cause.message : 'Could not start microphone capture.');
      }
      setStatus('idle');
    }
  }, [finishSession, status]);

  return { status, error, start, stop, cancel };
}
