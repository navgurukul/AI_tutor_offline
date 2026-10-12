import type { ReactNode } from 'react';

import styles from '@/styles/placeholder.module.css';

import { profileMessages } from '../messages';

interface PlaceholderPageProps {
  title: string;
  /** The buttons that lead on to the next screen. */
  children: ReactNode;
}

/** A plain stand-in page: its title, a note that it is a placeholder, and the way on. */
export function PlaceholderPage({ title, children }: PlaceholderPageProps) {
  return (
    <main className={styles.page}>
      <div className={styles.card}>
        <h1 className="h2">{title}</h1>
        <p className={`text-sm ${styles.note}`}>{profileMessages.placeholder}</p>
        <div className={styles.actions}>{children}</div>
      </div>
    </main>
  );
}
