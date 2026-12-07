import { ArrowUp, X } from 'lucide-react';
import { useEffect, useImperativeHandle, useRef, type FormEvent, type KeyboardEvent, type Ref } from 'react';
import IconButton from '../../../shared/components/IconButton';
import MicButton from './MicButton';
import styles from './Composer.module.css';

type Props = {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  // The mic in the box was tapped: start listening, or stop.
  onMic?: (e?: React.SyntheticEvent) => void;
  // The cross beside the listening tick: drop what was heard.
  onCancel?: (e?: React.SyntheticEvent) => void;
  listening?: boolean;
  hint?: string;
  busy?: boolean;
  // Another mic on the page is listening: only this box's mic waits; Send still works.
  micBusy?: boolean;
  inputRef?: Ref<HTMLTextAreaElement>;
  boxRef?: Ref<HTMLFormElement>;
};

// The box a question waits in until the student sends it.
// A filled field a shade deeper than the page (green-tint), with one underline that
// turns pink in use. When listening is true, the input is hidden and an animated wave
// with status text takes over.
export default function Composer({
  value,
  onChange,
  onSend,
  onMic,
  onCancel,
  listening = false,
  hint = '',
  busy = false,
  micBusy = false,
  inputRef,
  boxRef,
}: Props) {
  const canSend = !busy && !listening && value.trim() !== '';

  const field = useRef<HTMLTextAreaElement>(null);
  useImperativeHandle(inputRef, () => field.current as HTMLTextAreaElement, []);

  useEffect(() => {
    if (listening && field.current) {
      field.current.scrollTop = field.current.scrollHeight;
    }
  }, [listening, value]);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (canSend) onSend();
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      if (canSend) onSend();
    }
  }

  return (
    <form
      ref={boxRef}
      className={[styles.box, listening && styles.inUse].filter(Boolean).join(' ')}
      onSubmit={submit}
      data-inspect="Composer"
    >
      <textarea
        className={styles.input}
        ref={field}
        rows={1}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={onKeyDown}
        readOnly={listening}
        placeholder="Type your question"
        aria-label="Type your question"
      />

      {/* Under the text, so the words have the full width of the box. */}
      <div className={styles.row}>
        <p className={`caption ${styles.hint}`} role="status">
          {/* Only for show: the bars don't follow the voice. */}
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

        {/* Listening: the mic is the tick, with a cross beside it. Nothing
            can be sent meanwhile, so Send makes way for the cross. */}
        {onMic && (
          <MicButton
            size="inline"
            listening={listening}
            busy={busy || micBusy}
            onClick={(e) => {
              e?.stopPropagation();
              onMic(e);
            }}
          />
        )}
        {listening ? (
          <button
            type="button"
            className={styles.cancel}
            aria-label="Cancel"
            onClick={(e) => {
              e?.stopPropagation();
              e?.preventDefault();
              onCancel?.(e);
            }}
          >
            <X aria-hidden="true" />
          </button>
        ) : (
          <IconButton
            type="submit"
            variant="filled"
            className={styles.send}
            label="Send"
            disabled={!canSend}
          >
            <ArrowUp aria-hidden="true" />
          </IconButton>
        )}
      </div>
    </form>
  );
}
