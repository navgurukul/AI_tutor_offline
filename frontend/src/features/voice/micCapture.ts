export type SttMessage =
  | { type: 'ready'; model: string; sample_rate: number }
  | { type: 'speech_started'; at_ms: number }
  | { type: 'partial'; text: string }
  | {
      type: 'final';
      text: string;
      reason: 'silence' | 'stop' | 'max_length';
      duration_ms: number;
      decode_ms: number;
    }
  | { type: 'error'; code: string; detail: string };

export interface MicCapture {
  socket: WebSocket;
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

function parseMessage(data: string): SttMessage {
  const value: unknown = JSON.parse(data);
  if (typeof value !== 'object' || value === null || !('type' in value)) {
    throw new Error('Speech service sent an invalid event.');
  }
  return value as SttMessage;
}

export async function openMicCapture(
  onMessage: (message: SttMessage) => void,
): Promise<MicCapture> {
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new Error('This browser does not support microphone capture.');
  }

  const clientListeningStart = performance.now();
  const logStartup = (stage: string, stageStartedAt = clientListeningStart) => {
    const now = performance.now();
    console.info('[STT][STARTUP]', {
      stage,
      elapsedMs: elapsed(clientListeningStart, now),
      stageDurationMs: elapsed(stageStartedAt, now),
    });
  };
  const getUserMediaStartedAt = performance.now();
  console.info('[STT][MIC] microphone requested', {
    startupElapsedMs: elapsed(clientListeningStart, getUserMediaStartedAt),
  });
  let media: MediaStream;
  try {
    media = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
  } catch (error) {
    console.error('[STT][MIC] microphone request failed', {
      durationMs: elapsed(getUserMediaStartedAt, performance.now()),
      error,
    });
    throw error;
  }
  logStartup('get_user_media_granted', getUserMediaStartedAt);
  const trackSettings = media.getAudioTracks().map((track) => ({
    trackId: track.id,
    ...track.getSettings(),
  }));
  console.info('[STT][MIC] microphone granted', { trackSettings });
  const audioContextCreatedAt = performance.now();
  const audioContext = new AudioContext();
  logStartup('audio_context_created', audioContextCreatedAt);
  // Use the browser's same origin. Vite proxies /api WebSockets in development;
  // the packaged app serves the API and UI from the same loopback origin.
  const socketUrl = `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/api/v1/speech/stt/stream`;
  const socket = new WebSocket(socketUrl);
  socket.binaryType = 'arraybuffer';
  let source: MediaStreamAudioSourceNode | undefined;
  let worklet: AudioWorkletNode | undefined;
  let stopped = false;
  let completed = false;
  let closeRequested = false;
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
    bufferedAmount: socket.bufferedAmount,
    readyState: socket.readyState,
  });
  const stopCapture = (stopSource: StopSource, inferred = false) => {
    console.info('[STT][MIC] capture stopped', {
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
    closeRequested = true;
    stopCapture(stopSourceHint ?? 'unmount', stopSourceHint === undefined);
    if (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING) {
      socket.close();
    }
  };

  for (const track of media.getAudioTracks()) {
    track.addEventListener('ended', () => {
      console.info('[STT][MIC] stop source observed', {
        source: 'track_ended' satisfies StopSource,
        trackId: track.id,
        captureStopped: stopped,
        ...captureTiming(),
      });
    });
    track.addEventListener('mute', () => {
      console.info('[STT][MIC] track muted', { trackId: track.id });
    });
    track.addEventListener('unmute', () => {
      console.info('[STT][MIC] track unmuted', { trackId: track.id });
    });
  }
  audioContext.addEventListener('statechange', () => {
    console.info('[STT][AUDIO] AudioContext state changed', {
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
    await audioContext.resume();
    logStartup('audio_context_running', audioContextResumeStartedAt);
    console.info('[STT][WS] connecting', socketUrl);
    const websocketConnectStartedAt = performance.now();
    await new Promise<void>((resolve, reject) => {
      const timeout = window.setTimeout(() => reject(new Error('Tutor API connection timed out.')), 10000);
      socket.addEventListener('open', () => {
        window.clearTimeout(timeout);
        console.info('[STT][WS] connected');
        logStartup('websocket_connected', websocketConnectStartedAt);
        resolve();
      }, { once: true });
      socket.addEventListener('error', () => {
        window.clearTimeout(timeout);
        reject(new Error('Could not connect to the speech service.'));
      }, { once: true });
    });
    socket.addEventListener('error', () => {
      console.error('[STT][WS] error', {
        readyState: socket.readyState,
        bufferedAmount: socket.bufferedAmount,
        sessionDurationMs: elapsed(clientListeningStart, performance.now()),
      });
      stopSourceHint = 'error';
    });

    const ready = new Promise<void>((resolve, reject) => {
      const timeout = window.setTimeout(() => reject(new Error('Speech service did not become ready.')), 10000);
      const onHandshakeMessage = (event: MessageEvent<string>) => {
        let message: SttMessage;
        try {
          message = parseMessage(event.data);
        } catch (error) {
          window.clearTimeout(timeout);
          socket.removeEventListener('message', onHandshakeMessage);
          reject(error);
          return;
        }
        if (message.type === 'ready') {
          window.clearTimeout(timeout);
          socket.removeEventListener('message', onHandshakeMessage);
          resolve();
          onMessage(message);
        } else if (message.type === 'error') {
          window.clearTimeout(timeout);
          socket.removeEventListener('message', onHandshakeMessage);
          reject(new Error(message.detail));
        }
      };
      socket.addEventListener('message', onHandshakeMessage);
    });
    socket.addEventListener('message', (event: MessageEvent<string>) => {
      try {
        const message = parseMessage(event.data);
        if (message.type !== 'ready') {
          if (message.type === 'speech_started') {
            clientSpeechStarted = performance.now();
            console.info('[STT][WS] speech_started', message);
          } else if (message.type === 'partial') {
            clientFirstPartial ??= performance.now();
            console.info('[STT][WS] partial mode=replace', message.text);
          } else if (message.type === 'final') {
            clientFinal = performance.now();
            completed = true;
            stopSourceHint = 'final_received';
            console.info('[STT][WS] final mode=replace', message);
            console.info('[STT][LATENCY]', {
              captureStartToFirstAudioMs: elapsed(clientListeningStart, clientFirstAudio),
              firstAudioToSpeechStartMs: elapsed(clientFirstAudio, clientSpeechStarted),
              firstAudioToFirstPartialMs: elapsed(clientFirstAudio, clientFirstPartial),
              firstAudioToFinalMs: elapsed(clientFirstAudio, clientFinal),
              speechStartToFirstPartialMs: elapsed(clientSpeechStarted, clientFirstPartial),
              speechStartToFinalMs: elapsed(clientSpeechStarted, clientFinal),
              totalSessionMs: elapsed(clientListeningStart, clientFinal),
            });
          } else if (message.type === 'error') {
            completed = true;
            stopSourceHint = 'error';
            console.error('[STT][WS] error', message);
          }
          onMessage(message);
        }
      } catch {
        onMessage({ type: 'error', code: 'STT_BAD_EVENT', detail: 'Speech service sent an invalid event.' });
      }
    });
    socket.addEventListener('close', (event: CloseEvent) => {
      console.info('[STT][WS] closed', {
        code: event.code,
        reason: event.reason,
        wasClean: event.wasClean,
        completed,
        closeRequested,
        readyState: socket.readyState,
        bufferedAmount: socket.bufferedAmount,
        sessionDurationMs: elapsed(clientListeningStart, performance.now()),
        workletBlocksReceived,
        workletSamplesReceived,
        blocksSent: audioPcmBlocksSent,
        samplesSent: audioSamplesSent,
        blocksDroppedBecauseSocketNotOpen,
      });
      stopCapture('ws_close');
      if (!completed && !closeRequested) {
        stopSourceHint = 'error';
        onMessage({ type: 'error', code: 'STT_DISCONNECTED', detail: 'Speech connection closed before a transcript was received.' });
      }
    }, { once: true });
    socket.send(JSON.stringify({ type: 'start', sample_rate: 16000, language: 'en-IN' }));
    const readyWaitStartedAt = performance.now();
    await ready;
    logStartup('stt_ready', readyWaitStartedAt);

    const workletLoadStartedAt = performance.now();
    await audioContext.audioWorklet.addModule('/pcm16-worklet.js');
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
        if (socket.readyState === WebSocket.OPEN) {
          clientFirstAudio ??= performance.now();
          socket.send(event.data);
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
          console.info('[STT][AUDIO] capture started', {
            audioContextState: audioContext.state,
            microphoneTracksActive: media.getTracks().every((track) => track.readyState === 'live'),
          });
        } else if (diagnostic.type === 'stats') {
          console.info('[STT][AUDIO] frames_sent', {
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
            websocketReadyState: socket.readyState,
            bufferedAmount: socket.bufferedAmount,
          });
        }
      }
    };
    source.connect(worklet);
    // The worklet emits silence to the output while remaining active for capture.
    worklet.connect(audioContext.destination);
    console.info('[STT][MIC] capture started', {
      audioContextState: audioContext.state,
      sampleRate: audioContext.sampleRate,
      websocketReadyState: socket.readyState,
    });

    return {
      socket,
      stop: () => {
        if (socket.readyState === WebSocket.OPEN) {
          socket.send(JSON.stringify({ type: 'stop' }));
          stopCapture('ui_click', true);
        }
      },
      close,
    };
  } catch (error) {
    console.error('[STT][MIC] capture setup failed', error);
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
