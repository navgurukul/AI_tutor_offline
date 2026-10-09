import type { ReactNode } from 'react';

import styles from '@/styles/chat.module.css';

import { chatMessages } from '../messages';

interface EmptyStateProps {
  /** The class and subject as students say it, such as "Class 10 Science". */
  book: string;
  /** The text box, centred under the greeting. Voice will put the mic here. */
  children: ReactNode;
}

export function EmptyState({ book, children }: EmptyStateProps) {
  const { empty } = chatMessages;
  return (
    <div className={styles.empty}>
      <div className={styles.emptyColumn}>
        <div className={styles.greeting}>
          <p className={`text-lg ${styles.book}`}>{book}</p>
          <h1 className="h2">{empty.title}</h1>
        </div>
        <div className={styles.ask}>{children}</div>
        <p className={`text-sm ${styles.intro}`}>{empty.intro(book)}</p>
      </div>
    </div>
  );
}
