import { useCallback, useEffect, useRef, useState } from 'react';

import { openMicCapture, type MicCapture, type SttMessage } from './micCapture';

export type TranscriberStatus = 'idle' | 'starting' | 'listening' | 'stopping';

export function useTranscriber(onTranscript: (text: string) => void) {
  const [status, setStatus] = useState<TranscriberStatus>('idle');
  const [error, setError] = useState('');
  const capture = useRef<MicCapture | null>(null);
  const startupAbort = useRef<AbortController | null>(null);
  const mounted = useRef(false);
  const generation = useRef(0);
  const transcriptCallback = useRef(onTranscript);
  transcriptCallback.current = onTranscript;

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      generation.current += 1;
      startupAbort.current?.abort();
      startupAbort.current = null;
      capture.current?.close();
      capture.current = null;
    };
  }, []);

  const stop = useCallback(() => {
    if (status === 'starting') {
      generation.current += 1;
      startupAbort.current?.abort();
      startupAbort.current = null;
      setStatus('idle');
      return;
    }
    if (status === 'listening') {
      setStatus('stopping');
      capture.current?.stop();
    }
  }, [status]);

  // Drops the capture without waiting for its final transcript, which would otherwise land late.
  const cancel = useCallback(() => {
    generation.current += 1;
    startupAbort.current?.abort();
    startupAbort.current = null;
    capture.current?.close();
    capture.current = null;
    setStatus('idle');
  }, []);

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
        if (message.type === 'partial' || message.type === 'final') transcriptCallback.current(message.text);
        if (message.type === 'error') {
          setError(message.detail);
          capture.current?.close();
          capture.current = null;
          setStatus('idle');
        } else if (message.type === 'final') {
          capture.current?.close();
          capture.current = null;
          setStatus('idle');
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
