import type { Problem } from '@/api/types';
import { messages } from '@/constants/messages';

import { AlertIcon, CloseIcon } from './icons';

/** Shows a problem as the API wrote it: `detail` and `hint` are meant for students (03 §5). */
export function Banner({ problem, onDismiss }: { problem: Problem; onDismiss?: () => void }) {
  return (
    <div className="banner" role="alert">
      <span className="banner-icon">
        <AlertIcon />
      </span>
      <div className="banner-text">
        <p className="banner-detail">{problem.detail}</p>
        {problem.hint && <p className="banner-hint">{problem.hint}</p>}
      </div>
      {onDismiss && (
        <button type="button" className="banner-dismiss" aria-label={messages.common.dismiss} onClick={onDismiss}>
          <CloseIcon />
        </button>
      )}
    </div>
  );
}
