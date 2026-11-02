import type { ChatLanguage } from '../chatTypes';
import styles from './VoiceControl.module.css';

type Props = {
  language: ChatLanguage;
  onLanguage: (language: ChatLanguage) => void;
};

const languages: { id: ChatLanguage; label: string; lang: string }[] = [
  { id: 'en-IN', label: 'English', lang: 'en' },
  { id: 'hi-IN', label: 'हिन्दी', lang: 'hi' },
];

// What the student speaks and the tutor answers in. Each is named in its own language, so a student
// who reads only one of them can still find it.
export default function LanguageControl({ language, onLanguage }: Props) {
  return (
    <div className={styles.speeds} role="group" aria-label="Language" data-inspect="LanguageControl">
      {languages.map((item) => (
        <button
          key={item.id}
          type="button"
          lang={item.lang}
          className={item.id === language ? `${styles.speed} ${styles.selected}` : styles.speed}
          aria-pressed={item.id === language}
          onClick={() => onLanguage(item.id)}
        >
          {item.label}
        </button>
      ))}
    </div>
  );
}
