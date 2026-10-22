import { useEffect, useRef, useState, type ButtonHTMLAttributes } from 'react';
import { reducedMotion } from '../../../shared/hooks/useTimeline';
import styles from './HistoryRow.module.css';

type Props = ButtonHTMLAttributes<HTMLButtonElement> & {
  title: string;
  active?: boolean;
  fresh?: boolean;
};

// When a chat gets its written title, the old one is rubbed out a letter at
// a time and the new one typed in, with a caret (MOTION.md 5.8).
function useRetitle(title: string) {
  // The words on show while the title changes; null once it has.
  const [typed, setTyped] = useState<string | null>(null);
  const last = useRef(title);

  useEffect(() => {
    const from = last.current;
    last.current = title;
    if (from === title || reducedMotion()) return;
    // Rub out at 18 ms a letter, then type at 45 ms a letter.
    let text = from;
    let timer = 0;
    const step = () => {
      if (text.length > 0 && !title.startsWith(text)) {
        text = text.slice(0, -1);
        setTyped(text);
        timer = window.setTimeout(step, 18);
      } else if (text.length < title.length) {
        text = title.slice(0, text.length + 1);
        setTyped(text);
        timer = window.setTimeout(step, 45);
      } else {
        setTyped(null);
      }
    };
    timer = window.setTimeout(step, 0);
    return () => {
      window.clearTimeout(timer);
      setTyped(null);
    };
  }, [title]);

  return { shown: typed ?? title, typing: typed !== null };
}

export default function HistoryRow({
  title,
  active = false,
  fresh = false,
  className,
  type = 'button',
  ...rest
}: Props) {
  const { shown, typing } = useRetitle(title);
  const classes = [styles.row, active && styles.active, fresh && styles.fresh, className]
    .filter(Boolean)
    .join(' ');
  return (
    <button
      type={type}
      className={classes}
      aria-current={active ? 'page' : undefined}
      title={title}
      aria-label={title}
      data-inspect="HistoryRow"
      {...rest}
    >
      <span className={styles.title} aria-hidden="true">
        {shown}
        {typing && <span className={styles.caret} />}
      </span>
    </button>
  );
}

