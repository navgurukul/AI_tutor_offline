import { useEffect, useState } from 'react';
import { X } from 'lucide-react';
import Button from '../../shared/components/Button';
import { useSay } from '../../shared/hooks/useSay';
import type { AboutMeInput, ExplainStyle } from '../profiles/profileTypes';
import { ExplainGroup, PersonalizationChoices } from './AboutChoices';
import styles from './Practice.module.css';

type Props = {
  name: string;
  initial: AboutMeInput;
  // Resolves once saved; a failure leaves it open to try again.
  onDone: (about: AboutMeInput) => Promise<void>;
  // Back to the chat without saving.
  onCancel: () => void;
  voiceOn?: boolean;
};

// My preferences: how the student likes things explained, what they enjoy across the 4
// personalization categories (interests, hobbies, favourite games, movie preferences), and what
// the tutor has learned about them from their questions, each one theirs to change or take back.
export default function GetToKnowYou({ name, initial, onDone, onCancel, voiceOn = true }: Props) {
  const [interests, setInterests] = useState<string[]>(initial.interests ?? []);
  const [hobbies, setHobbies] = useState<string[]>(initial.hobbies ?? []);
  const [favouriteGames, setFavouriteGames] = useState<string[]>(initial.favouriteGames ?? []);
  const [moviePreferences, setMoviePreferences] = useState<string[]>(initial.moviePreferences ?? []);
  const [style, setStyle] = useState<ExplainStyle | null>(initial.explainStyle ?? null);
  const [notes, setNotes] = useState<string[]>(initial.notes ?? []);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const say = useSay();

  const hello = `Tell me again what you enjoy, ${name}. I use it for examples.`;
  useEffect(() => {
    if (voiceOn) say(hello);
    // Said once, as it opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const save = async () => {
    setSaving(true);
    setFailed(false);
    try {
      await onDone({
        interests,
        hobbies,
        favouriteGames,
        moviePreferences,
        explainStyle: style,
        notes,
      });
    } catch {
      setFailed(true);
      setSaving(false);
    }
  };

  return (
    <div className={styles.aboutPageScroller}>
      <div className={styles.aboutPageContent} role="form" aria-labelledby="my-preferences">
        <header className={styles.aboutHeader}>
          <h1 id="my-preferences" className={styles.aboutTitle}>
            My Preferences
          </h1>
          <p className={`text ${styles.aboutLead}`}>{hello}</p>
        </header>

        <ExplainGroup value={style} onPick={(s) => setStyle(s === style ? null : s)} />

        <PersonalizationChoices
          interests={interests}
          hobbies={hobbies}
          favouriteGames={favouriteGames}
          moviePreferences={moviePreferences}
          onChangeInterests={setInterests}
          onChangeHobbies={setHobbies}
          onChangeFavouriteGames={setFavouriteGames}
          onChangeMoviePreferences={setMoviePreferences}
          className={styles.aboutCategories}
        />

        {notes.length > 0 && (
          <div className={styles.notesSection}>
            <h3 className={styles.categoryTitle}>
              <span aria-hidden="true">🧠</span> What I Remember
            </h3>
            <p className={`text-sm ${styles.notesHint}`}>
              From our chats. Tap ✕ to make me forget one.
            </p>
            <ul className={styles.notes} aria-label="What the tutor remembers">
              {notes.map((note) => (
                <li key={note} className={styles.note}>
                  <span>{note}</span>
                  <button
                    type="button"
                    className={styles.forget}
                    aria-label={`Forget: ${note}`}
                    onClick={() => setNotes((now) => now.filter((n) => n !== note))}
                  >
                    <X aria-hidden="true" />
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {failed && (
          <p className="text-sm" role="alert" style={{ color: 'var(--error-text)' }}>
            I couldn’t save that. Please try again.
          </p>
        )}
        <div className={styles.saveCancelRow}>
          <Button variant="primary" busy={saving} onClick={() => void save()}>
            Save
          </Button>
          <Button variant="outline" onClick={onCancel} disabled={saving}>
            Cancel
          </Button>
        </div>
      </div>
    </div>
  );
}
