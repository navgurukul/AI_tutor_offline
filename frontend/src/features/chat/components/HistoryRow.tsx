import styles from '@/styles/chat.module.css';

interface HistoryRowProps {
  title: string;
  active: boolean;
  onClick: () => void;
}

/** One chat in the sidebar. A long title stays on one line, and shows in full on hover. */
export function HistoryRow({ title, active, onClick }: HistoryRowProps) {
  const classes = active ? `${styles.historyRow} ${styles.historyRowActive}` : styles.historyRow;
  return (
    <button
      type="button"
      className={classes}
      aria-current={active ? 'page' : undefined}
      title={title}
      onClick={onClick}
    >
      <span className={styles.historyTitle}>{title}</span>
    </button>
  );
}
