import { Check, Mic } from 'lucide-react'
import type { ButtonHTMLAttributes, Ref } from 'react'
import styles from './MicButton.module.css'

type Props = ButtonHTMLAttributes<HTMLButtonElement> & {
  // `body` sits on the mascot on the empty chat, `dock` on the smaller
  // mascot under the messages, `inline` in the text box beside Send.
  size?: 'docked' | 'empty' | 'body' | 'dock' | 'inline'
  listening?: boolean
  // Off while an answer is being worked on. Unlike `disabled`, the mic keeps
  // keyboard focus, so Space works again the moment the answer is in.
  busy?: boolean
  ref?: Ref<HTMLButtonElement>
}

// Tap once to listen, tap again to stop. The one on the mascot's body sits
// on the empty chat, the smaller one under the messages.
export default function MicButton({ size = 'docked', listening = false, busy = false, className, type = 'button', onClick, ...rest }: Props) {
  const classes = [
    styles.mic,
    size === 'empty' && styles.empty,
    (size === 'body' || size === 'dock') && styles.body,
    size === 'dock' && styles.dock,
    size === 'inline' && styles.inline,
    listening && styles.listening,
    className,
  ]
    .filter(Boolean)
    .join(' ')
  const handleClick = (event: React.MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    event.stopPropagation();
    if (!busy && onClick) {
      onClick(event);
    }
  };

  return (
    <button
      type={type}
      className={classes}
      aria-label={listening ? 'Stop listening' : 'Speak your question'}
      aria-pressed={listening}
      aria-disabled={busy || undefined}
      onClick={handleClick}
      data-inspect={size === 'docked' || size === 'dock' || size === 'inline' ? 'MicDocked' : 'MicEmptyState'}
      {...rest}
    >
      {listening && (
        <>
          <span className={styles.ring} aria-hidden="true" />
          <span className={styles.ring} aria-hidden="true" />
        </>
      )}
      {listening ? <Check aria-hidden="true" /> : <Mic aria-hidden="true" />}
    </button>
  )
}
