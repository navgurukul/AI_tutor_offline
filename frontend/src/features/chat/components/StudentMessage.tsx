import styles from '@/styles/chat.module.css';

import { chatMessages } from '../messages';

export function StudentMessage({ text }: { text: string }) {
  return (
    <div className={styles.row}>
      <p className={styles.bubble}>
        <span className="visually-hidden">{chatMessages.youAsked}</span>
        {text}
      </p>
    </div>
  );
}
