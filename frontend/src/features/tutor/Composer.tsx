import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';

import { Button } from '../../components/Button';
import { SendIcon, StopIcon } from '../../components/icons';
import { MicButton } from '../voice/MicButton';
import { useTranscriber } from '../voice/useTranscriber';

const MAX_QUESTION_CHARS = 1000; // TurnCreate.question in the contract

interface ComposerProps {
  busy: boolean;
  onAsk: (question: string) => void;
  onStop: () => void;
}

export function Composer({ busy, onAsk, onStop }: ComposerProps) {
  const [text, setText] = useState('');
  const input = useRef<HTMLTextAreaElement>(null);
  const question = text.trim();
  const transcriber = useTranscriber(setText);

  // Back in the box whenever an answer ends, ready for the next question.
  useEffect(() => {
    if (!busy) input.current?.focus();
  }, [busy]);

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
      <MicButton status={transcriber.status} disabled={busy} onStart={() => void transcriber.start()} onStop={transcriber.stop} />
      {busy ? (
        <Button variant="quiet" onClick={onStop}>
          <StopIcon /> Stop
        </Button>
      ) : (
        <Button type="submit" disabled={!question || transcriber.status !== 'idle'}>
          <SendIcon /> Send
        </Button>
      )}
      {transcriber.error && <span className="voice-error" role="alert">{transcriber.error}</span>}
    </form>
  );
}
