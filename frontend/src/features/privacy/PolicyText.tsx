import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { POLICY_TEXT } from './policy';
import styles from './Privacy.module.css';

// The full policy, from the bundled policy.md: it reads with no internet.
export default function PolicyText() {
  return (
    <div className={styles.policy}>
      <ReactMarkdown remarkPlugins={[remarkGfm]}>{POLICY_TEXT}</ReactMarkdown>
    </div>
  );
}
