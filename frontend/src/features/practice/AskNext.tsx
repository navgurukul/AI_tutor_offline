import { Chip } from '../../shared/components/Chip';
import styles from './Practice.module.css';

type Props = {
  // What the student could ask next ("What are the types of force?"), online only.
  questions: string[];
  // A tap asks it as a new question, searched on its own.
  onAsk: (question: string) => void;
  busy?: boolean;
};

// Inside the latest answer, above Hear Again: one or two questions to keep learning.
export default function AskNext({ questions, onAsk, busy = false }: Props) {
  if (!questions.length) return null;
  return (
    <div className={styles.next} role="group" aria-label="Ask next" data-inspect="AskNext">
      <span className="text-sm weight-bold">Ask next</span>
      <div className={styles.row}>
        {questions.map((question) => (
          <Chip key={question} onClick={() => onAsk(question)} disabled={busy}>
            ➡️ {question}
          </Chip>
        ))}
      </div>
    </div>
  );
}
