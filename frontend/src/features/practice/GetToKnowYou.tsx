import { useEffect, useState } from 'react';
import { X } from 'lucide-react';
import Button from '../../shared/components/Button';
import { useSay } from '../../shared/hooks/useSay';
import conversation from '../chat/components/Conversation.module.css';
import type { AboutMeInput, ExplainStyle } from '../profiles/profileTypes';
import { InterestChoices, StyleChoices } from './AboutChoices';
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

// About me: what the student enjoys, how they like things explained, and what the tutor has
// learned about them from their questions, each one theirs to change or take back. The first
// meeting itself is FirstChat (and the profile wizard's last two steps).
export default function GetToKnowYou({ name, initial, onDone, onCancel, voiceOn = true }: Props) {
  const [picked, setPicked] = useState<string[]>(initial.interests);
  const [style, setStyle] = useState<ExplainStyle | null>(initial.explainStyle);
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
      await onDone({ interests: picked, explainStyle: style, notes });
    } catch {
      setFailed(true);
      setSaving(false);
    }
  };

  const tutor = (text: string) => <p className={`text weight-medium ${styles.tutorLine}`}>{text}</p>;

  return (
    <div className={conversation.scroller}>
      <div className={`${conversation.column} ${styles.getToKnow}`} role="form" aria-label="About me">
        {tutor(hello)}
        <InterestChoices picked={picked} onChange={setPicked} />

        {tutor('How do you like things explained?')}
        <StyleChoices value={style} onPick={(s) => setStyle(s === style ? null : s)} />

        {notes.length > 0 && (
          <>
            {tutor('What I remember from our chats. Tap ✕ to make me forget one.')}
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
          </>
        )}

        {failed && (
          <p className="text-sm" role="alert">
            I couldn’t save that. Please try again.
          </p>
        )}
        <div className={styles.row}>
          <Button busy={saving} onClick={() => void save()}>
            Save
          </Button>
          <Button variant="text" onClick={onCancel} disabled={saving}>
            Cancel
          </Button>
        </div>
      </div>
    </div>
  );
}
