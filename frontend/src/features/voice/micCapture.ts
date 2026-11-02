import { connectSttStream, type SttConnection, type SttLanguage, type SttMessage } from '../../api/ws';
import { recordEngineModel } from './lastEngine';

export type { SttMessage } from '../../api/ws';

export interface MicCapture {
  stop: () => void;
  close: () => void;
}

type StopSource =
  | 'ui_click'
  | 'final_received'
  | 'error'
  | 'unmount'
  | 'ws_close'
  | 'track_ended'
  | 'audio_context_state';

function devLog(...values: unknown[]) {
  if (import.meta.env.DEV) console.info(...values);
}

function devError(...values: unknown[]) {
  if (import.meta.env.DEV) console.error(...values);
}

export async function openMicCapture(
  onMessage: (message: SttMessage) => void,
  signal?: AbortSignal,
  options: { lang?: SttLanguage } = {},
): Promise<MicCapture> {
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new Error('This browser does not support microphone capture.');
  }

  const clientListeningStart = performance.now();
  const logStartup = (stage: string, stageStartedAt = clientListeningStart) => {
    const now = performance.now();
    devLog('[STT][STARTUP]', {
      stage,
      elapsedMs: elapsed(clientListeningStart, now),
      stageDurationMs: elapsed(stageStartedAt, now),
    });
  };
  const getUserMediaStartedAt = performance.now();
  devLog('[STT][MIC] microphone requested', {
    startupElapsedMs: elapsed(clientListeningStart, getUserMediaStartedAt),
  });
  let media: MediaStream;
  const mediaRequest = navigator.mediaDevices.getUserMedia({
    audio: {
      channelCount: 1,
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    },
  });
  try {
    media = await waitForAbort(mediaRequest, signal);
  } catch (error) {
    if (signal?.aborted) {
      void mediaRequest.then(
        (lateMedia) => lateMedia.getTracks().forEach((track) => track.stop()),
        () => undefined,
      );
    }
    devError('[STT][MIC] microphone request failed', {
      durationMs: elapsed(getUserMediaStartedAt, performance.now()),
      error,
    });
    throw error;
  }
  if (signal?.aborted) {
    media.getTracks().forEach((track) => track.stop());
    throw abortError();
  }
  logStartup('get_user_media_granted', getUserMediaStartedAt);
  const trackSettings = media.getAudioTracks().map((track) => ({
    trackId: track.id,
    ...track.getSettings(),
  }));
  devLog('[STT][MIC] microphone granted', { trackSettings });
  const audioContextCreatedAt = performance.now();
  let audioContext: AudioContext;
  try {
    audioContext = new AudioContext();
  } catch (error) {
    media.getTracks().forEach((track) => track.stop());
    throw error;
  }
  logStartup('audio_context_created', audioContextCreatedAt);
  let connection: SttConnection | undefined;
  let source: MediaStreamAudioSourceNode | undefined;
  let worklet: AudioWorkletNode | undefined;
  let stopped = false;
  let transportFailed = false;
  let clientFirstAudio: number | undefined;
  let clientSpeechStarted: number | undefined;
  let clientFirstPartial: number | undefined;
  let clientFinal: number | undefined;
  let stopSourceHint: StopSource | undefined;
  let workletBlocksReceived = 0;
  let workletSamplesReceived = 0;
  let audioPcmBlocksSent = 0;
  let audioSamplesSent = 0;
  let blocksDroppedBecauseSocketNotOpen = 0;
  let audioNonzeroSamplesSent = 0;

  const captureTiming = () => ({
    sessionDurationMs: elapsed(clientListeningStart, performance.now()),
    firstAudioDurationMs: elapsed(clientFirstAudio, performance.now()),
    workletBlocksReceived,
    workletSamplesReceived,
    blocksSent: audioPcmBlocksSent,
    samplesSent: audioSamplesSent,
    blocksDroppedBecauseSocketNotOpen,
    bufferedAmount: connection?.bufferedAmount ?? 0,
    readyState: connection?.readyState ?? null,
  });
  const stopCapture = (stopSource: StopSource, inferred = false) => {
    devLog('[STT][MIC] capture stopped', {
      source: stopSource,
      sourceConfidence: inferred ? 'INFERRED' : 'OBSERVED',
      alreadyStopped: stopped,
      ...captureTiming(),
    });
    if (stopped) return;
    stopped = true;
    if (worklet) worklet.port.onmessage = null;
    source?.disconnect();
    worklet?.disconnect();
    media.getTracks().forEach((track) => track.stop());
    if (audioContext.state !== 'closed') void audioContext.close();
  };
  const close = () => {
    signal?.removeEventListener('abort', onAbort);
    stopCapture(stopSourceHint ?? 'unmount', stopSourceHint === undefined);
    connection?.close();
  };
  const onAbort = () => close();
  signal?.addEventListener('abort', onAbort, { once: true });
  if (signal?.aborted) {
    close();
    throw abortError();
  }

  for (const track of media.getAudioTracks()) {
    track.addEventListener('ended', () => {
      devLog('[STT][MIC] stop source observed', {
        source: 'track_ended' satisfies StopSource,
        trackId: track.id,
        captureStopped: stopped,
        ...captureTiming(),
      });
    });
    track.addEventListener('mute', () => {
      devLog('[STT][MIC] track muted', { trackId: track.id });
    });
    track.addEventListener('unmute', () => {
      devLog('[STT][MIC] track unmuted', { trackId: track.id });
    });
  }
  audioContext.addEventListener('statechange', () => {
    devLog('[STT][AUDIO] AudioContext state changed', {
      state: audioContext.state,
      ...(audioContext.state === 'closed'
        ? {
            source: 'audio_context_state' satisfies StopSource,
            captureStopped: stopped,
          }
        : {}),
      ...captureTiming(),
    });
  });

  try {
    const audioContextResumeStartedAt = performance.now();
    await waitForAbort(audioContext.resume(), signal);
    logStartup('audio_context_running', audioContextResumeStartedAt);
    devLog('[STT][WS] connecting');
    const websocketConnectStartedAt = performance.now();
    const readyWaitStartedAt = websocketConnectStartedAt;
    const connectStream = async () => {
      if (stopped || signal?.aborted) return;
      try {
        const conn = await connectSttStream((message: SttMessage) => {
          if (message.type === 'ready') {
            recordEngineModel(message.model);
            return;
          }
          if (message.type === 'speech_started') {
            clientSpeechStarted = performance.now();
            devLog('[STT][WS] speech_started', message);
          } else if (message.type === 'partial') {
            clientFirstPartial ??= performance.now();
            devLog('[STT][WS] partial received');
          } else if (message.type === 'final') {
            clientFinal = performance.now();
            stopSourceHint = 'final_received';
            stopCapture('final_received');
            devLog('[STT][WS] final received', {
              reason: message.reason,
              durationMs: message.duration_ms,
              decodeMs: message.decode_ms,
            });
            devLog('[STT][LATENCY]', {
              captureStartToFirstAudioMs: elapsed(clientListeningStart, clientFirstAudio),
              firstAudioToSpeechStartMs: elapsed(clientFirstAudio, clientSpeechStarted),
              firstAudioToFirstPartialMs: elapsed(clientFirstAudio, clientFirstPartial),
              firstAudioToFinalMs: elapsed(clientFirstAudio, clientFinal),
              speechStartToFirstPartialMs: elapsed(clientSpeechStarted, clientFirstPartial),
              speechStartToFinalMs: elapsed(clientSpeechStarted, clientFinal),
              totalSessionMs: elapsed(clientListeningStart, clientFinal),
            });
          } else if (message.type === 'error') {
            transportFailed = true;
            stopSourceHint = 'error';
            stopCapture('error');
            devError('[STT][WS] error', { code: message.code });
          }
          onMessage(message);
        }, signal, options.lang);
        connection = conn;
      } catch (err) {
        devError('[STT][WS] connect error', err);
        // Going on would show a microphone that listens with nowhere to send the audio.
        throw err;
      }
    };
    await connectStream();
    logStartup('websocket_connected', websocketConnectStartedAt);
    logStartup('stt_ready', readyWaitStartedAt);

    const workletLoadStartedAt = performance.now();
    await waitForAbort(audioContext.audioWorklet.addModule('/pcm16-worklet.js'), signal);
    if (stopped || transportFailed) throw abortError();
    logStartup('audio_worklet_loaded', workletLoadStartedAt);
    source = audioContext.createMediaStreamSource(media);
    worklet = new AudioWorkletNode(audioContext, 'pcm16-worklet', {
      numberOfInputs: 1,
      numberOfOutputs: 1,
      outputChannelCount: [1],
    });
    worklet.port.onmessage = (event: MessageEvent<ArrayBuffer>) => {
      if (event.data instanceof ArrayBuffer) {
        if (workletBlocksReceived === 0) logStartup('first_worklet_pcm');
        const pcm = new Int16Array(event.data);
        workletBlocksReceived += 1;
        workletSamplesReceived += pcm.length;
        if (connection?.sendAudio(event.data)) {
          clientFirstAudio ??= performance.now();
          audioPcmBlocksSent += 1;
          if (audioPcmBlocksSent === 1) logStartup('first_pcm_sent');
          audioSamplesSent += pcm.length;
          for (let i = 0; i < pcm.length; i += 1) {
            if (pcm[i] !== 0) audioNonzeroSamplesSent += 1;
          }
        } else {
          blocksDroppedBecauseSocketNotOpen += 1;
        }
      } else if (typeof event.data === 'object' && event.data !== null) {
        const diagnostic = event.data as {
          type?: string;
          pcmBlocks?: number;
          totalSamples?: number;
          totalNonzeroSamples?: number;
        };
        if (diagnostic.type === 'started') {
          logStartup('audio_worklet_started');
          devLog('[STT][AUDIO] capture started', {
            audioContextState: audioContext.state,
            microphoneTracksActive: media.getTracks().every((track) => track.readyState === 'live'),
          });
        } else if (diagnostic.type === 'stats') {
          devLog('[STT][AUDIO] frames_sent', {
            workletBlocksReceived,
            workletSamplesReceived,
            pcmBlocksSent: audioPcmBlocksSent,
            totalSamples: audioSamplesSent,
            blocksDroppedBecauseSocketNotOpen,
            audioDurationMs: audioDurationMs(audioSamplesSent),
            nonzeroSamples: audioNonzeroSamplesSent,
            workletTotalSamples: diagnostic.totalSamples,
            workletPcmBlocks: diagnostic.pcmBlocks,
            workletNonzeroSamples: diagnostic.totalNonzeroSamples,
            websocketReadyState: connection?.readyState ?? null,
            bufferedAmount: connection?.bufferedAmount ?? 0,
          });
        }
      }
    };
    source.connect(worklet);
    // The worklet emits silence to the output while remaining active for capture.
    worklet.connect(audioContext.destination);
    devLog('[STT][MIC] capture started', {
      audioContextState: audioContext.state,
      sampleRate: audioContext.sampleRate,
      websocketReadyState: connection?.readyState ?? null,
    });

    return {
      stop: () => {
        stopped = true;
        connection?.stop();
        stopCapture('ui_click', true);
      },
      close: () => {
        stopped = true;
        close();
      },
    };
  } catch (error) {
    devError('[STT][MIC] capture setup failed', error);
    stopSourceHint = 'error';
    stopCapture('error');
    close();
    throw error;
  }
}

function elapsed(start: number | undefined, end: number | undefined): number | null {
  return start === undefined || end === undefined ? null : Math.round(end - start);
}

function audioDurationMs(totalSamples: number): number {
  return totalSamples / 16000 * 1000;
}

function abortError(): DOMException {
  return new DOMException('Microphone startup was cancelled.', 'AbortError');
}

function waitForAbort<T>(promise: Promise<T>, signal?: AbortSignal): Promise<T> {
  if (!signal) return promise;
  if (signal.aborted) return Promise.reject(abortError());
  return new Promise<T>((resolve, reject) => {
    const onAbort = () => reject(abortError());
    signal.addEventListener('abort', onAbort, { once: true });
    promise.then(
      (value) => {
        signal.removeEventListener('abort', onAbort);
        resolve(value);
      },
      (error: unknown) => {
        signal.removeEventListener('abort', onAbort);
        reject(error);
      },
    );
  });
}
