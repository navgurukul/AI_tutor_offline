import { useCallback, useEffect, useRef, useState } from 'react';

import { openMicCapture, type MicCapture, type SttMessage } from './micCapture';

export type TranscriberStatus = 'idle' | 'starting' | 'listening' | 'stopping';

export function combineTranscripts(accumulated: string, current: string): string {
  const acc = accumulated.trim();
  const cur = current.trim();
  if (!acc) return cur;
  if (!cur) return acc;
  return `${acc} ${cur}`;
}

export function useTranscriber(onTranscript: (text: string) => void) {
  const [status, setStatus] = useState<TranscriberStatus>('idle');
  const [error, setError] = useState('');
  const capture = useRef<MicCapture | null>(null);
  const startupAbort = useRef<AbortController | null>(null);
  const mounted = useRef(false);
  const generation = useRef(0);
  const transcriptCallback = useRef(onTranscript);
  transcriptCallback.current = onTranscript;

  const accumulatedTranscript = useRef('');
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

      // Fallback safety timeout if backend does not return final within 800ms
      stopTimeoutRef.current = window.setTimeout(() => {
        if (mounted.current && isStopping.current) {
          finishSession();
        }
      }, 800);
    }
  }, [finishSession, status]);

  // Drops the capture without waiting for its final transcript, which would otherwise land late.
  const cancel = useCallback(() => {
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
    setError('');
    setStatus('starting');
    accumulatedTranscript.current = '';
    isStopping.current = false;
    const current = ++generation.current;
    const controller = new AbortController();
    startupAbort.current = controller;
    try {
      const opened = await openMicCapture((message: SttMessage) => {
        if (!mounted.current || generation.current !== current) return;
        if (message.type === 'partial') {
          const full = combineTranscripts(accumulatedTranscript.current, message.text);
          transcriptCallback.current(full);
        } else if (message.type === 'final') {
          accumulatedTranscript.current = combineTranscripts(
            accumulatedTranscript.current,
            message.text,
          );
          transcriptCallback.current(accumulatedTranscript.current);

          if (isStopping.current) {
            finishSession();
          }
        } else if (message.type === 'error') {
          setError(message.detail);
          finishSession();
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
  }, [finishSession, status]);

  return { status, error, start, stop, cancel };
}
