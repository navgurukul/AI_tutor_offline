import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';

import { Button } from '../../components/Button';
import { SendIcon, StopIcon } from '../../components/icons';
import { openMicCapture, type MicCapture, type SttMessage } from '../voice/micCapture';

const MAX_QUESTION_CHARS = 1000; // TurnCreate.question in the contract

interface ComposerProps {
  busy: boolean;
  onAsk: (question: string) => void;
  onStop: () => void;
}

export function Composer({ busy, onAsk, onStop }: ComposerProps) {
  const [text, setText] = useState('');
  const [listening, setListening] = useState(false);
  const [starting, setStarting] = useState(false);
  const [voiceError, setVoiceError] = useState('');
  const capture = useRef<MicCapture | null>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const question = text.trim();

  // Back in the box whenever an answer ends, ready for the next question.
  useEffect(() => {
    if (!busy) input.current?.focus();
  }, [busy]);

  useEffect(() => () => capture.current?.close(), []);

  async function toggleMicrophone() {
    setVoiceError('');
    if (capture.current) {
      capture.current.stop();
      return;
    }
    try {
      setStarting(true);
      setListening(true);
      const opened = await openMicCapture((message: SttMessage) => {
        if (message.type === 'partial' || message.type === 'final') setText(message.text);
        if (message.type === 'error') {
          setVoiceError(message.detail);
          capture.current?.close();
          capture.current = null;
          setListening(false);
        }
        if (message.type === 'final') {
          capture.current?.close();
          capture.current = null;
          setListening(false);
        }
      });
      capture.current = opened;
      setStarting(false);
    } catch (error) {
      setVoiceError(error instanceof Error ? error.message : 'Could not start microphone capture.');
      setListening(false);
      setStarting(false);
    }
  }

  function submit(event?: FormEvent) {
    event?.preventDefault();
    if (!question || busy) return;
    onAsk(question);
    setText('');
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // Enter sends and Shift+Enter starts a new line, except while a keyboard is composing a word.
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  return (
    <form className="composer" onSubmit={submit}>
      <label htmlFor="question" className="visually-hidden">
        Your question
      </label>
      <textarea
        id="question"
        ref={input}
        rows={1}
        maxLength={MAX_QUESTION_CHARS}
        placeholder="Ask a question from your textbook…"
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={onKeyDown}
      />
      <Button variant="quiet" type="button" disabled={busy || starting} onClick={() => void toggleMicrophone()}>
        {starting ? 'Starting…' : listening ? <><StopIcon /> Stop recording</> : 'Speak'}
      </Button>
      {busy ? (
        <Button variant="quiet" onClick={onStop}>
          <StopIcon /> Stop
        </Button>
      ) : (
        <Button type="submit" disabled={!question || listening}>
          <SendIcon /> Send
        </Button>
      )}
      {voiceError && <span className="voice-error" role="alert">{voiceError}</span>}
    </form>
  );
}
