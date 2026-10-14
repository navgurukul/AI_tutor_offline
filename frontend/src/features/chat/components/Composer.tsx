import { ArrowUp, Check, Mic } from 'lucide-react';
import { type FormEvent, type KeyboardEvent, type Ref, useEffect, useRef } from 'react';
import IconButton from '../../../shared/components/IconButton';
import styles from './Composer.module.css';

type Props = {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  // Goes back to the mic. Left out where the way back is under the box.
  onSpeak?: () => void;
  listening?: boolean;
  hint?: string;
  // True while an answer is being worked on: the student can still type.
  busy?: boolean;
  // The text field, so a screen can move focus to it.
  inputRef?: Ref<HTMLTextAreaElement>;
};

// The box for typing a question. Speaking comes first, so this only shows
// once the student asks to type.
export default function Composer({
  value,
  onChange,
  onSend,
  onSpeak,
  listening = false,
  hint = '',
  busy = false,
  inputRef,
}: Props) {
  const canSend = !busy && !listening && value.trim() !== '';
  const localRef = useRef<HTMLTextAreaElement | null>(null);

  const setRef = (node: HTMLTextAreaElement | null) => {
    localRef.current = node;
    if (typeof inputRef === 'function') {
      inputRef(node);
    } else if (inputRef) {
      (inputRef as React.MutableRefObject<HTMLTextAreaElement | null>).current = node;
    }
  };

  useEffect(() => {
    if (listening && localRef.current) {
      localRef.current.scrollTop = localRef.current.scrollHeight;
    }
  }, [listening, value]);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (canSend) onSend();
  }

  // Enter sends, Shift+Enter adds a line.
  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      if (canSend) onSend();
    }
  }

  return (
    <form
      className={`${styles.composer} ${listening ? styles.listeningComposer : ''}`}
      onSubmit={submit}
      data-inspect="Composer"
    >
      <textarea
        className={styles.input}
        ref={setRef}
        rows={1}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={onKeyDown}
        readOnly={listening}
        placeholder="Type your question"
        aria-label="Type your question"
      />

      <div className={styles.row}>
        <p className={`caption ${styles.hint}`} role="status">
          {listening && (
            <span className={styles.wave} aria-hidden="true">
              <span />
              <span />
              <span />
              <span />
            </span>
          )}
          {hint}
        </p>

        {onSpeak && (
          <IconButton
            label={listening ? 'Stop Listening' : 'Speak Instead'}
            className={listening ? `${styles.speak} ${styles.listening}` : styles.speak}
            aria-pressed={listening}
            disabled={busy}
            onClick={onSpeak}
          >
            {listening ? <Check aria-hidden="true" /> : <Mic aria-hidden="true" />}
          </IconButton>
        )}

        {!listening && (
          <IconButton
            type="submit"
            variant="filled"
            label="Send"
            disabled={!canSend}
            className={styles.sendButton}
          >
            <ArrowUp aria-hidden="true" />
          </IconButton>
        )}
      </div>
    </form>
  );
}
