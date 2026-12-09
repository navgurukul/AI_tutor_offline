import { Plus } from 'lucide-react';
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

export interface ChoiceOption {
  value: string;
  label: string;
  emoji: string;
}

export interface CategorySpec {
  id: 'interests' | 'hobbies' | 'favouriteGames' | 'moviePreferences';
  label: string;
  emoji: string;
  options: ChoiceOption[];
  placeholder: string;
}

export const CATEGORIES: CategorySpec[] = [
  {
    id: 'interests',
    label: 'Interests',
    emoji: '🌟',
    options: [
      { value: 'space', label: 'Space', emoji: '🚀' },
      { value: 'science', label: 'Science', emoji: '🔬' },
      { value: 'animals', label: 'Animals', emoji: '🐾' },
      { value: 'plants', label: 'Plants & Farming', emoji: '🌱' },
    ],
    placeholder: 'Like astronomy or nature',
  },
  {
    id: 'hobbies',
    label: 'Hobbies',
    emoji: '🎯',
    options: [
      { value: 'drawing', label: 'Drawing', emoji: '🎨' },
      { value: 'cooking', label: 'Cooking', emoji: '🍳' },
      { value: 'music', label: 'Music', emoji: '🎵' },
      { value: 'dance', label: 'Dance', emoji: '💃' },
      { value: 'cycling', label: 'Cycling', emoji: '🚴' },
      { value: 'reading', label: 'Reading stories', emoji: '📖' },
    ],
    placeholder: 'Like origami or singing',
  },
  {
    id: 'favouriteGames',
    label: 'Favourite Games',
    emoji: '🏆',
    options: [
      { value: 'cricket', label: 'Cricket', emoji: '🏏' },
      { value: 'football', label: 'Football', emoji: '⚽' },
      { value: 'kabaddi', label: 'Kabaddi', emoji: '🤸' },
      { value: 'badminton', label: 'Badminton', emoji: '🏸' },
      { value: 'video games', label: 'Video games', emoji: '🎮' },
    ],
    placeholder: 'Like chess or basketball',
  },
  {
    id: 'moviePreferences',
    label: 'Movie Preferences',
    emoji: '🎬',
    options: [
      { value: 'comedy', label: 'Comedy', emoji: '😂' },
      { value: 'superhero', label: 'Superhero', emoji: '🦸' },
      { value: 'action', label: 'Action', emoji: '💥' },
      { value: 'animation', label: 'Animation', emoji: '🎬' },
      { value: 'sci-fi', label: 'Sci-Fi', emoji: '🚀' },
    ],
    placeholder: 'Like adventure or mystery',
  },
];

export interface PersonalizationChoicesProps {
  interests: string[];
  hobbies: string[];
  favouriteGames: string[];
  moviePreferences: string[];
  onChangeInterests: (picked: string[]) => void;
  onChangeHobbies: (picked: string[]) => void;
  onChangeFavouriteGames: (picked: string[]) => void;
  onChangeMoviePreferences: (picked: string[]) => void;
  className?: string;
}

export function PersonalizationChoices({
  interests,
  hobbies,
  favouriteGames,
  moviePreferences,
  onChangeInterests,
  onChangeHobbies,
  onChangeFavouriteGames,
  onChangeMoviePreferences,
  className,
}: PersonalizationChoicesProps) {
  const [customInputs, setCustomInputs] = useState<Record<string, string>>({
    interests: '',
    hobbies: '',
    favouriteGames: '',
    moviePreferences: '',
  });
  // The group whose "+ Add your own" chip is open as a box, if any.
  const [adding, setAdding] = useState<CategorySpec['id'] | null>(null);

  const valueMap: Record<CategorySpec['id'], { list: string[]; update: (v: string[]) => void }> = {
    interests: { list: interests, update: onChangeInterests },
    hobbies: { list: hobbies, update: onChangeHobbies },
    favouriteGames: { list: favouriteGames, update: onChangeFavouriteGames },
    moviePreferences: { list: moviePreferences, update: onChangeMoviePreferences },
  };

  const toggle = (catId: CategorySpec['id'], val: string) => {
    const { list, update } = valueMap[catId];
    update(list.includes(val) ? list.filter((v: string) => v !== val) : [...list, val]);
  };

  const addOther = (catId: CategorySpec['id']) => {
    const raw = customInputs[catId] ?? '';
    const clean = raw.trim().replace(/\s+/g, ' ').slice(0, 30);
    const { list, update } = valueMap[catId];
    if (clean && !list.some((v) => v.toLowerCase() === clean.toLowerCase())) {
      update([...list, clean]);
    }
    setCustomInputs((prev) => ({ ...prev, [catId]: '' }));
    setAdding(null);
  };

  const closeAdding = (catId: CategorySpec['id']) => {
    setCustomInputs((prev) => ({ ...prev, [catId]: '' }));
    setAdding(null);
  };

  return (
    <div className={className ?? styles.categoryScroll}>
      {CATEGORIES.map((cat) => {
        const { list } = valueMap[cat.id];
        const custom = list.filter((v) => !cat.options.some((o) => o.value === v));
        const inputVal = customInputs[cat.id] ?? '';

        return (
          <div key={cat.id} className={styles.categoryGroup} role="group" aria-label={cat.label}>
            <h3 className={styles.categoryTitle}>
              <span aria-hidden="true">{cat.emoji}</span> {cat.label}
            </h3>

            <div className={styles.choices}>
              {cat.options.map((option) => {
                const on = list.includes(option.value);
                return (
                  <button
                    key={option.value}
                    type="button"
                    className={[styles.choice, on && styles.chosen].filter(Boolean).join(' ')}
                    aria-pressed={on}
                    onClick={() => toggle(cat.id, option.value)}
                  >
                    <span aria-hidden="true">{option.emoji}</span> {option.label}
                  </button>
                );
              })}
              {custom.map((val) => (
                <button
                  key={val}
                  type="button"
                  className={`${styles.choice} ${styles.chosen}`}
                  aria-pressed="true"
                  onClick={() => toggle(cat.id, val)}
                >
                  <span aria-hidden="true">⭐</span> {val}
                </button>
              ))}
              {/* Their own, typed: a chip that opens into a box in the row. */}
              {adding === cat.id ? (
                <span className={styles.addBox}>
                  <input
                    className={styles.addInput}
                    value={inputVal}
                    maxLength={30}
                    placeholder={cat.placeholder}
                    aria-label={`Add your own ${cat.label.toLowerCase()}`}
                    autoFocus
                    onChange={(e) =>
                      setCustomInputs((prev) => ({ ...prev, [cat.id]: e.target.value }))
                    }
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        addOther(cat.id);
                      } else if (e.key === 'Escape') {
                        e.preventDefault();
                        e.stopPropagation();
                        closeAdding(cat.id);
                      }
                    }}
                    onBlur={() => {
                      if (!inputVal.trim()) closeAdding(cat.id);
                    }}
                  />
                  <button
                    type="button"
                    className={styles.addConfirm}
                    disabled={!inputVal.trim()}
                    // Before the box's blur, so a tap here adds rather than closes.
                    onPointerDown={(e) => e.preventDefault()}
                    onClick={() => addOther(cat.id)}
                  >
                    Add
                  </button>
                </span>
              ) : (
                <button
                  type="button"
                  className={`${styles.choice} ${styles.addChip}`}
                  onClick={() => setAdding(cat.id)}
                >
                  <Plus aria-hidden="true" /> Add Your Own
                </button>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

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

// How to explain, headed like the groups of what they enjoy: first in the profile wizard's
// "Tell me about you" and in My preferences.
export function ExplainGroup({ value, onPick }: StyleProps) {
  return (
    <div className={styles.categoryGroup} role="group" aria-label="How Should I Explain?">
      <h3 className={styles.categoryTitle}>
        <span aria-hidden="true">💬</span> How Should I Explain?
      </h3>
      <StyleChoices value={value} onPick={onPick} />
    </div>
  );
}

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
