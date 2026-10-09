import styles from '@/styles/chat.module.css';

import type { Exchange } from '../chatTypes';
import { chatMessages } from '../messages';
import { StudentMessage } from './StudentMessage';
import { TutorAnswer } from './TutorAnswer';

/** A log, so screen readers hear each answer as it arrives. */
export function MessageList({ exchanges }: { exchanges: Exchange[] }) {
  return (
    <div className={styles.list} role="log" aria-label={chatMessages.conversation}>
      {exchanges.map((exchange, index) => (
        <div key={index} className={styles.exchange}>
          <StudentMessage text={exchange.question} />
          <TutorAnswer exchange={exchange} />
        </div>
      ))}
    </div>
  );
}
