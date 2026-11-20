import { useState } from 'react';
import type { LearnedItem } from '../../api/types';
import Button from '../../shared/components/Button';
import { interestLabel } from './learnText';
import styles from './Practice.module.css';

type Props = {
  items: LearnedItem[];
  // Takes back what was learned from this answer's question. A failure leaves it to try again.
  onUndo: () => Promise<void>;
  busy?: boolean;
};

/** "football" as "you like football"; a note as the tutor wrote it: "finds fractions hard". */
export function learnedText(items: LearnedItem[]): string {
  return items
    .map((item) => (item.kind === 'interest' ? `you like ${interestLabel(item.text)}` : item.text))
    .join(', ');
}

// Under an answer: what the online tutor learned from the student's question, so nothing is
// remembered without the student seeing it. Everything learned is also in About me.
export default function LearnedLine({ items, onUndo, busy = false }: Props) {
  const [state, setState] = useState<'shown' | 'undoing' | 'undone'>('shown');

  if (state === 'undone') {
    return (
      <p className={`text-sm ${styles.learned}`} role="status">
        Okay, I won’t remember that.
      </p>
    );
  }

  return (
    <p className={`text-sm ${styles.learned}`} role="status">
      <span aria-hidden="true">🧠</span> I’ll remember: {learnedText(items)}.
      <Button
        variant="text"
        busy={state === 'undoing'}
        disabled={busy}
        onClick={async () => {
          setState('undoing');
          try {
            await onUndo();
            setState('undone');
          } catch {
            setState('shown');
          }
        }}
      >
        Undo
      </Button>
    </p>
  );
}
