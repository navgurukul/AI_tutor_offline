import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';

import { cancelSpeech } from '../../shared/utils/ttsHelper';
import { recordEngine } from './lastEngine';
import { openMicCapture, type MicCapture, type SttMessage } from './micCapture';
import { watchLeave } from './leaveWatch';
import { claimMic, micHeldByOther, releaseMic, subscribeMic } from './oneMic';
import { onDeviceSpeech, type EngineChoice, type SpeechEngine } from './onDeviceSpeech';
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
  openSherpa: openMicCapture,
  reportFailure: (reason) => onDeviceSpeech.reportFailure(reason),
};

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

export function useTranscriber(onTranscript: (text: string) => void) {
  const [status, setStatus] = useState<TranscriberStatus>('idle');
  const [error, setError] = useState('');
  const capture = useRef<MicCapture | null>(null);
  const startupAbort = useRef<AbortController | null>(null);
  const mounted = useRef(false);
  const generation = useRef(0);
  const userRequestedStop = useRef(false);
  const transcriptCallback = useRef(onTranscript);
  transcriptCallback.current = onTranscript;

  const accumulatedTranscript = useRef('');
  // The words on screen, which Sherpa continues from when Web Speech fails mid-dictation.
  const shownTranscript = useRef('');
  const isStopping = useRef(false);
  const stopTimeoutRef = useRef<number | null>(null);

  // Another mic on the page (the Your turn card's, or the dock's) is listening: this one waits.
  const me = useRef({});
  const micElsewhere = useSyncExternalStore(
    subscribeMic,
    () => micHeldByOther(me.current),
    () => false,
  );
  // Every way a dictation ends comes back here, and gives the mic back.
  const toIdle = useCallback(() => {
    releaseMic(me.current);
    setStatus('idle');
  }, []);

  useEffect(() => {
    mounted.current = true;
    const self = me.current;
    return () => {
      releaseMic(self);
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
    toIdle();
  }, [toIdle]);

  const stop = useCallback(() => {
    userRequestedStop.current = true;
    if (status === 'starting') {
      generation.current += 1;
      startupAbort.current?.abort();
      startupAbort.current = null;
      accumulatedTranscript.current = '';
      toIdle();
      return;
    }
    if (status === 'listening') {
      // Blur and a hidden page can both call this before the next render: stop once.
      if (isStopping.current) return;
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
  }, [finishSession, status, toIdle]);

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
    toIdle();
  }, [toIdle]);

  // Switching to another app ends the dictation like a second tap: what was heard so far stays,
  // and the mic closes, so nothing said elsewhere is heard.
  useEffect(() => {
    if (status !== 'starting' && status !== 'listening') return;
    return watchLeave(stop);
  }, [status, stop]);

  const start = useCallback(async () => {
    if (!mounted.current || status !== 'idle' || startupAbort.current || capture.current) return;
    if (!claimMic(me.current)) return;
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

    const show = (text: string) => {
      shownTranscript.current = text;
      transcriptCallback.current(text);
    };

    // Web Speech failed mid-dictation: Sherpa listens on, after the words already on screen.
    const continueWithSherpa = async (reason: string) => {
      browserEngines.reportFailure(reason);
      logEngine('sherpa', `Web Speech failed during dictation (${reason})`);
      capture.current?.close();
      capture.current = null;
      accumulatedTranscript.current = shownTranscript.current;
      if (isStopping.current) {
        finishSession();
        return;
      }
      try {
        const opened = await browserEngines.openSherpa(onMessage);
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
      const opened = await openDictation(onMessage, controller.signal);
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
      toIdle();
    }
  }, [finishSession, status, toIdle]);

  return { status, error, start, stop, cancel, micElsewhere };
}
