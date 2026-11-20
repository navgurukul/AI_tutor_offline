import { useId, useState } from 'react';
import Button from '../../shared/components/Button';
import type { ExplainStyle } from '../profiles/profileTypes';
import { INTEREST_OPTIONS, MAX_INTERESTS } from './learnText';
import styles from './Practice.module.css';

export const STYLES: { value: ExplainStyle; label: string; said: string }[] = [
  { value: 'short', label: '⚡ Short and quick', said: 'Short and quick, please.' },
  { value: 'steps', label: '🪜 Step by step, with examples', said: 'Step by step, with examples.' },
];

type InterestProps = {
  picked: string[];
  onChange: (picked: string[]) => void;
};

// What the student enjoys: the app's hobbies to tap, and their own to type. Used as the profile
// is made and in About me.
export function InterestChoices({ picked, onChange }: InterestProps) {
  const [other, setOther] = useState('');
  const otherId = useId();
  const full = picked.length >= MAX_INTERESTS;
  const custom = picked.filter((value) => !INTEREST_OPTIONS.some((o) => o.value === value));

  const toggle = (value: string) =>
    onChange(
      picked.includes(value)
        ? picked.filter((v) => v !== value)
        : picked.length < MAX_INTERESTS
          ? [...picked, value]
          : picked,
    );

  // Enter in the box adds it, and must not submit a form around it.
  const addOther = (event?: { preventDefault: () => void }) => {
    event?.preventDefault();
    const value = other.trim().replace(/\s+/g, ' ').slice(0, 30);
    if (value && !full && !picked.some((v) => v.toLowerCase() === value.toLowerCase())) {
      onChange([...picked, value]);
    }
    setOther('');
  };

  return (
    <>
      <div className={styles.choices} role="group" aria-label="What you enjoy">
        {INTEREST_OPTIONS.map((option) => {
          const on = picked.includes(option.value);
          return (
            <button
              key={option.value}
              type="button"
              className={[styles.choice, on && styles.chosen].filter(Boolean).join(' ')}
              aria-pressed={on}
              disabled={!on && full}
              onClick={() => toggle(option.value)}
            >
              <span aria-hidden="true">{option.emoji}</span> {option.label}
            </button>
          );
        })}
        {custom.map((value) => (
          <button
            key={value}
            type="button"
            className={`${styles.choice} ${styles.chosen}`}
            aria-pressed="true"
            onClick={() => toggle(value)}
          >
            <span aria-hidden="true">⭐</span> {value}
          </button>
        ))}
      </div>
      {/* A div, not a form: this sits inside the profile wizard's own form. */}
      <div className={styles.otherRow}>
        <label htmlFor={otherId} className="text-sm">
          Something else?
        </label>
        <input
          id={otherId}
          className={styles.otherInput}
          value={other}
          maxLength={30}
          placeholder="Like chess or karate"
          disabled={full}
          onChange={(event) => setOther(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter') addOther(event);
          }}
        />
        <Button
          type="button"
          variant="outline"
          disabled={!other.trim() || full}
          onClick={() => addOther()}
        >
          Add
        </Button>
      </div>
    </>
  );
}

type StyleProps = {
  value: ExplainStyle | null;
  onPick: (style: ExplainStyle) => void;
};

// How the student likes things explained.
export function StyleChoices({ value, onPick }: StyleProps) {
  return (
    <div className={styles.row} role="group" aria-label="How you like things explained">
      {STYLES.map((option) => (
        <button
          key={option.value}
          type="button"
          className={[styles.choice, value === option.value && styles.chosen].filter(Boolean).join(' ')}
          aria-pressed={value === option.value}
          onClick={() => onPick(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
