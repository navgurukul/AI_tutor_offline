import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';

import { Button } from '@/components/Button';
import { SendIcon, StopIcon } from '@/components/icons';

import { MAX_QUESTION_CHARS } from './constants';
import { tutorMessages } from './messages';

interface ComposerProps {
  busy: boolean;
  onAsk: (question: string) => void;
  onStop: () => void;
}

export function Composer({ busy, onAsk, onStop }: ComposerProps) {
  const [text, setText] = useState('');
  const input = useRef<HTMLTextAreaElement>(null);
  const question = text.trim();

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
        {tutorMessages.composer.label}
      </label>
      <textarea
        id="question"
        ref={input}
        rows={1}
        maxLength={MAX_QUESTION_CHARS}
        placeholder={tutorMessages.composer.placeholder}
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={onKeyDown}
      />
      {busy ? (
        <Button variant="quiet" onClick={onStop}>
          <StopIcon /> {tutorMessages.composer.stop}
        </Button>
      ) : (
        <Button type="submit" disabled={!question}>
          <SendIcon /> {tutorMessages.composer.send}
        </Button>
      )}
    </form>
  );
}
