import { CircleX, X } from 'lucide-react';

import type { Problem } from '@/api/types';
import { messages } from '@/shared/constants/messages';
import styles from '@/styles/components.module.css';

import { IconButton } from './IconButton';

/** Shows a problem as the API wrote it: `detail` and `hint` are meant for students (03 §5). */
export function Banner({ problem, onDismiss }: { problem: Problem; onDismiss?: () => void }) {
  return (
    <div className={styles.banner} role="alert">
      <CircleX aria-hidden="true" />
      <div className={styles.bannerText}>
        <p className="text weight-medium">{problem.detail}</p>
        {problem.hint && <p className="text-sm">{problem.hint}</p>}
      </div>
      {onDismiss && (
        <IconButton label={messages.common.dismiss} className={styles.bannerDismiss} onClick={onDismiss}>
          <X aria-hidden="true" />
        </IconButton>
      )}
    </div>
  );
}
