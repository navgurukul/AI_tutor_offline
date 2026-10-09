import { useCallback, useEffect, useRef, useState } from 'react';

import { openMicCapture, type MicCapture, type SttMessage } from './micCapture';

export type TranscriberStatus = 'idle' | 'starting' | 'listening' | 'stopping';

interface TranscriberCallbacks {
  /** The words heard so far, while the student is still speaking. */
  onPartial: (text: string) => void;
  /** The whole transcript, once listening has ended. Empty when nothing was heard. */
  onFinal: (text: string) => void;
}

/**
 * Listens through the microphone and streams the audio to tutor-api's STT. `stop` ends listening
 * and waits for the final transcript; `cancel` ends it and throws the words away.
 */
export function useTranscriber({ onPartial, onFinal }: TranscriberCallbacks) {
  const [status, setStatus] = useState<TranscriberStatus>('idle');
  const [error, setError] = useState('');
  const capture = useRef<MicCapture | null>(null);
  const startupAbort = useRef<AbortController | null>(null);
  const mounted = useRef(false);
  // Each start gets a number, so a cancelled or replaced session can't report late.
  const generation = useRef(0);
  const callbacks = useRef({ onPartial, onFinal });
  callbacks.current = { onPartial, onFinal };

  const release = useCallback(() => {
    generation.current += 1;
    startupAbort.current?.abort();
    startupAbort.current = null;
    capture.current?.close();
    capture.current = null;
  }, []);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      release();
    };
  }, [release]);

  const cancel = useCallback(() => {
    release();
    setStatus('idle');
  }, [release]);

  const stop = useCallback(() => {
    if (status === 'starting') {
      cancel();
      return;
    }
    if (status === 'listening') {
      setStatus('stopping');
      capture.current?.stop();
    }
  }, [status, cancel]);

  const start = useCallback(async () => {
    if (!mounted.current || status !== 'idle' || startupAbort.current || capture.current) return;
    setError('');
    setStatus('starting');
    const current = ++generation.current;
    const controller = new AbortController();
    startupAbort.current = controller;
    try {
      const opened = await openMicCapture((message: SttMessage) => {
        if (!mounted.current || generation.current !== current) return;
        if (message.type === 'partial') callbacks.current.onPartial(message.text);
        if (message.type === 'error') {
          setError(message.detail);
          capture.current?.close();
          capture.current = null;
          setStatus('idle');
        } else if (message.type === 'final') {
          capture.current?.close();
          capture.current = null;
          setStatus('idle');
          callbacks.current.onFinal(message.text);
        }
      }, controller.signal);
      if (!mounted.current || generation.current !== current) {
        opened.close();
        return;
      }
      startupAbort.current = null;
      capture.current = opened;
      setStatus('listening');
    } catch (cause) {
      if (!mounted.current || generation.current !== current) return;
      startupAbort.current = null;
      if (!(cause instanceof DOMException && cause.name === 'AbortError')) {
        setError(cause instanceof Error ? cause.message : 'Could not start microphone capture.');
      }
      setStatus('idle');
    }
  }, [status]);

  return { status, error, start, stop, cancel };
}
