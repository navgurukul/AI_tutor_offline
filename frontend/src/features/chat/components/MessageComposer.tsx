import { ArrowUp, Mic, Square } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';

import { IconButton } from '@/shared/components/IconButton';
import styles from '@/styles/chat.module.css';

import { MAX_QUESTION_CHARS } from '../constants';
import { chatMessages } from '../messages';

interface MessageComposerProps {
  busy: boolean;
  onAsk: (question: string) => void;
  onStop: () => void;
  /** Goes back to the mic. Left out where the way back is under the box. */
  onSpeak?: () => void;
  /** The label for the way back to the mic. */
  speakLabel?: string;
}

export function MessageComposer({ busy, onAsk, onStop, onSpeak, speakLabel }: MessageComposerProps) {
  const [text, setText] = useState('');
  const input = useRef<HTMLTextAreaElement>(null);
  const question = text.trim();
  const { composer } = chatMessages;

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
    <form className={styles.composer} onSubmit={submit}>
      {onSpeak && speakLabel && (
        <IconButton label={speakLabel} className={styles.speak} onClick={onSpeak}>
          <Mic aria-hidden="true" />
        </IconButton>
      )}
      <textarea
        ref={input}
        className={styles.input}
        rows={1}
        maxLength={MAX_QUESTION_CHARS}
        placeholder={composer.label}
        aria-label={composer.label}
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={onKeyDown}
      />
      {busy ? (
        <IconButton label={composer.stop} variant="filled" onClick={onStop}>
          <Square aria-hidden="true" />
        </IconButton>
      ) : (
        <IconButton type="submit" label={composer.send} variant="filled" disabled={!question}>
          <ArrowUp aria-hidden="true" />
        </IconButton>
      )}
    </form>
  );
}
