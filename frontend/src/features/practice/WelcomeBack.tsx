import Button from '../../shared/components/Button';
import { Chip } from '../../shared/components/Chip';
import { RECAP_QUESTION, sinceText } from './learnText';
import styles from './Practice.module.css';

type Props = {
  name: string;
  topic: string; // the chat's title: its first question, unless renamed
  place: string; // "Science, Chapter 8", or ""
  lastUsed: number;
  onAsk: (question: string) => void;
  onNewChat: () => void;
  busy?: boolean;
};

// Shown when a student comes back to a chat after a break. Made from what the chat already
// holds, not by a model, so it is the same offline and online. It never scolds for days missed.
export default function WelcomeBack({ name, topic, place, lastUsed, onAsk, onNewChat, busy }: Props) {
  return (
    <div className={styles.welcome} role="note" aria-label="Welcome back" data-inspect="WelcomeBack">
      <p className="text weight-bold">👋 Welcome back, {name}!</p>
      <p className="text">
        {sinceText(lastUsed).replace(/^./, (c) => c.toUpperCase())} we talked about “{topic}”
        {place ? ` in ${place}` : ''}. Shall we pick up from there?
      </p>
      <div className={styles.row}>
        <Chip className={styles.primaryChip} onClick={() => onAsk(RECAP_QUESTION)} disabled={busy}>
          🔁 Quick recap
        </Chip>
        <Button variant="text" onClick={onNewChat}>
          ✨ Something new
        </Button>
      </div>
    </div>
  );
}
