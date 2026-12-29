import { useEffect, useState } from 'react';
import { listPractice } from '../../api/endpoints/sessions';
import type { PracticeHistory } from '../../api/types';
import Button from '../../shared/components/Button';
import { formatLatexToUnicode } from '../../shared/utils/formatLatexToUnicode';
import conversation from '../chat/components/Conversation.module.css';
import styles from './Practice.module.css';

type Props = {
  profileId: string;
  name: string;
  onClose: () => void;
};

type Item = PracticeHistory['attempts'][number];

// What happened to each answer, in words a student reads at a glance. Never "wrong": the app
// only says right when it proved it, and otherwise the student judged themselves.
function result(item: Item): { label: string; tone: 'right' | 'had' | 'revise' | 'open' } {
  if (item.outcome === 'right') return { label: '✅ Right', tone: 'right' };
  if (item.self_check === 'got_it') return { label: '👍 You had it', tone: 'had' };
  if (item.self_check === 'missed') return { label: '🤔 To revise', tone: 'revise' };
  return { label: 'Answer shown', tone: 'open' };
}

// My practice: every practice question the student answered, their answer, and how it went.
export default function MyPractice({ profileId, name, onClose }: Props) {
  const [history, setHistory] = useState<PracticeHistory | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let current = true;
    listPractice(profileId)
      .then((found) => {
        if (current) setHistory(found);
      })
      .catch(() => {
        if (current) setFailed(true);
      });
    return () => {
      current = false;
    };
  }, [profileId]);

  const summary = history?.summary;

  return (
    <div className={conversation.scroller}>
      <div className={`${conversation.column} ${styles.getToKnow}`} aria-label="My practice">
        <div className={styles.practiceHeader}>
          <h2 className="title">📈 {name}’s practice</h2>
          <Button variant="text" onClick={onClose}>
            Back to chat
          </Button>
        </div>

        {failed && <p className="text">I couldn’t load your practice. Please try again.</p>}
        {!history && !failed && <p className={`text-sm ${styles.status}`}>Loading…</p>}

        {summary && (
          <div className={styles.tiles}>
            <div className={styles.tile}>
              <span className={styles.tileNumber}>{summary.answered}</span>
              <span className="text-sm">answered</span>
            </div>
            <div className={styles.tile}>
              <span className={styles.tileNumber}>{summary.right + summary.had_it}</span>
              <span className="text-sm">right or had it</span>
            </div>
            <div className={styles.tile}>
              <span className={styles.tileNumber}>{summary.to_revise}</span>
              <span className="text-sm">to revise</span>
            </div>
          </div>
        )}

        {history && history.attempts.length === 0 && (
          <p className="text">
            No practice yet. After an answer, try the 🎯 Your turn question and it will show here.
          </p>
        )}

        {history?.attempts.map((item) => {
          const shown = result(item);
          return (
            <div key={item.attempt_id} className={styles.practiceItem}>
              <p className="text weight-medium">{item.question}</p>
              <p className={`text-sm ${styles.yours}`}>
                <span className={styles.yoursLabel}>Your answer:</span> {formatLatexToUnicode(item.reply)}
              </p>
              <p className="text-sm">
                <span className={`${styles.badge} ${styles[shown.tone]}`}>{shown.label}</span>
                {item.attempt > 1 && <span className={styles.status}> · try {item.attempt}</span>}
                <span className={styles.status}>
                  {' '}
                  · {new Date(item.created_at).toLocaleDateString()}
                </span>
              </p>
            </div>
          );
        })}
      </div>
    </div>
  );
}
