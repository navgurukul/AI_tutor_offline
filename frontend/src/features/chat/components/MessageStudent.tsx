import type { Animal } from '../../../shared/utils/animals';
import MarkdownRenderer from '../../../shared/components/MarkdownRenderer';
import { Figure } from '../../profiles/components/Avatar';
import styles from './MessageStudent.module.css';

type Props = {
  children: string;
  // The small follow-up, like "Make it simpler".
  small?: boolean;
  // Just sent: it rises into place from its bottom-right corner.
  fresh?: boolean;
  // The student's avatar, standing on the newest message only. Changing
  // `perchKey` drops it on again.
  perch?: Animal;
  perchKey?: string;
};

export default function MessageStudent({
  children,
  small = false,
  fresh = false,
  perch,
  perchKey,
}: Props) {
  return (
    <div className={[styles.row, fresh && styles.fresh].filter(Boolean).join(' ')}>
      <div className={small ? `${styles.bubble} ${styles.small}` : styles.bubble} data-inspect="StudentMessage">
        {perch && (
          <span key={perchKey} className={styles.perch} aria-hidden="true">
            <Figure animal={perch} badge={false} gaze={{ ampX: 0, ampY: 0, reach: 1, fixed: { dx: 1, dy: -1 } }} />
          </span>
        )}
        <span className="visually-hidden">You asked: </span>
        <MarkdownRenderer content={children} />
      </div>
    </div>
  );
}
