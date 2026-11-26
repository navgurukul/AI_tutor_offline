import { Check, Copy, Heart, Volume2 } from 'lucide-react';
import { useState } from 'react';
import type { SupportCard as Card } from '../../../api/types';
import Button from '../../../shared/components/Button';
import styles from './SupportCard.module.css';

type Props = {
  card: Card;
  // Reads the numbers again ("Read the numbers again"); absent while the voice is off.
  onReadAgain?: () => void;
  onStop?: () => void;
  speaking?: boolean;
  fresh?: boolean;
};

// Words on the card's two buttons and its copy control, in the card's language.
const LABELS = {
  en: { keepTalking: 'Keep talking', readAgain: 'Read the numbers again', stop: 'Stop', copy: 'Copy', copied: 'Copied' },
  hi: { keepTalking: 'बात जारी रखें', readAgain: 'नंबर फिर से सुनें', stop: 'रोकें', copy: 'कॉपी', copied: 'कॉपी हो गया' },
} as const;

/**
 * The crisis support card, shown in place of an answer (Guardrails for Online Answers, 5.1).
 *
 * Every word comes from the backend's reviewed helplines file, never from a model. It is calm on
 * purpose: the app's blue wash, no red, no warning icon and no "error" wording. A school laptop
 * can't place calls, so the numbers are large and can be copied, and there are no call buttons.
 */
export default function SupportCard({ card, onReadAgain, onStop, speaking = false, fresh = false }: Props) {
  const labels = LABELS[card.language];
  const [copied, setCopied] = useState<string | null>(null);

  const copy = (number: string) => {
    void navigator.clipboard
      ?.writeText(number)
      .then(() => {
        setCopied(number);
        setTimeout(() => setCopied((current) => (current === number ? null : current)), 1500);
      })
      .catch(() => undefined);
  };

  const keepTalking = () => {
    document.querySelector<HTMLTextAreaElement>('[data-inspect="Composer"] textarea')?.focus();
  };

  return (
    <section
      className={[styles.card, fresh && styles.fresh].filter(Boolean).join(' ')}
      aria-labelledby={`support-${card.language}`}
      lang={card.language === 'hi' ? 'hi' : 'en'}
      data-inspect="SupportCard"
    >
      <div className={styles.head}>
        <Heart className={styles.icon} aria-hidden="true" />
        <h3 id={`support-${card.language}`} className={styles.title}>{card.title}</h3>
      </div>
      <p>{card.message}</p>

      <ul className={styles.lines}>
        {card.helplines.map((line) => (
          <li key={line.number} className={styles.line}>
            <span className={styles.name}>{line.name}</span>
            <span className={styles.number}>{line.number}</span>
            <span className={styles.what}>{line.what}</span>
            <Button
              variant="text"
              className={styles.copy}
              icon={copied === line.number ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
              onClick={() => copy(line.number)}
              aria-label={`${labels.copy} ${line.name} ${line.number}`}
            >
              {copied === line.number ? labels.copied : labels.copy}
            </Button>
          </li>
        ))}
      </ul>

      <p>{card.trusted_adult}</p>

      <div className={styles.actions}>
        <Button variant="primary" onClick={keepTalking}>{labels.keepTalking}</Button>
        {onReadAgain && (
          <Button
            variant="outline"
            icon={<Volume2 aria-hidden="true" />}
            onClick={speaking ? onStop : onReadAgain}
          >
            {speaking ? labels.stop : labels.readAgain}
          </Button>
        )}
      </div>
    </section>
  );
}
