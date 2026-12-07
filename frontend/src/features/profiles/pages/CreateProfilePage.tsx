import { ArrowLeft, ArrowRight, Dices } from 'lucide-react';
import { useEffect, useId, useRef, useState, type CSSProperties, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import Button from '../../../shared/components/Button';
import { ClassChip } from '../../../shared/components/Chip';
import { animalOf, animals } from '../../../shared/utils/animals';
import { adjectives, cleanName, makeName, sameName } from '../../../shared/utils/names';
import { AvatarOption, Figure, type AvatarAct } from '../components/Avatar';
import NameInput from '../components/NameInput';
import SpeechBubble from '../components/SpeechBubble';
import ClassBooks from '../components/ClassBooks';
import Mascot, { type MascotMood } from '../../../shared/components/Mascot';
import { useSay } from '../../../shared/hooks/useSay';
import { useTimeline } from '../../../shared/hooks/useTimeline';
import { useStageFit } from '../../../shared/hooks/useStageFit';
import { PersonalizationChoices, StyleChoices } from '../../practice/AboutChoices';
import { answerPrivacy } from '../../../api/endpoints/privacy';
import PrivacyPoints from '../../privacy/PrivacyPoints';
import { PERSONAL_QUESTIONS, POLICY_VERSION } from '../../privacy/policy';
import { toUserProfile } from '../profileApi';
import { useProfileStore } from '../profileStore';
import { classNums, type ClassNum, type ExplainStyle } from '../profileTypes';
import styles from './CreateProfilePage.module.css';

const titles = [
  'Choose Your Avatar',
  'Pick a Name',
  'Pick Your Class',
  'Before We Start',
  'What Do You Enjoy?',
  'How Should I Explain?',
];
const prompts = [
  'Choose your avatar.',
  'Pick a name. This is what I will call you.',
  'Pick your class.',
  'Before we start, here is what happens to what you tell me.',
  'What do you enjoy doing? Pick as many as you like, or skip.',
  'Do you like answers short and quick, or step by step?',
];
// Step 4 is the privacy points: agreeing goes on to the personal questions; skipping them leaves
// out the hobby step, and the first chat does not ask it either. The last two (what they enjoy,
// how to explain) can be skipped too: the first chat asks them then (FirstChat firstChatAsks).
const PRIVACY_STEP = 4;
const ENJOY_STEP = 5;
const STYLE_STEP = 6;
const STEPS = titles.length;
type PrivacyChoice = 'agreed' | 'skipped';
const pips = Array.from({ length: STEPS }, (_, i) => i + 1);

export default function CreateProfilePage() {
  const { profiles, addProfile, replaceProfile } = useProfileStore();
  const navigate = useNavigate();
  const stepId = useId();
  const speak = useSay();
  const { at, cancel } = useTimeline();
  const fit = useStageFit();

  const [fromPicker] = useState(profiles.length > 0);
  const [step, setStep] = useState(1);
  const [animalId, setAnimalId] = useState<string>();
  const [name, setName] = useState('');
  const [typed, setTyped] = useState(false);
  const [classNum, setClassNum] = useState<ClassNum>();
  const [interests, setInterests] = useState<string[]>([]);
  const [hobbies, setHobbies] = useState<string[]>([]);
  const [favouriteGames, setFavouriteGames] = useState<string[]>([]);
  const [moviePreferences, setMoviePreferences] = useState<string[]>([]);
  const [style, setStyle] = useState<ExplainStyle | null>(null);
  const [privacy, setPrivacy] = useState<PrivacyChoice | null>(null);
  const [saving, setSaving] = useState(false);

  const hasPreferences =
    interests.length > 0 ||
    hobbies.length > 0 ||
    favouriteGames.length > 0 ||
    moviePreferences.length > 0;

  const [rolling, setRolling] = useState(false);
  const [dice, setDice] = useState(0);
  const [books, setBooks] = useState(0);
  const [gridMood, setGridMood] = useState<'idle' | 'happy'>('idle');
  const [gridAct, setGridAct] = useState<AvatarAct>({ kind: 'hop', n: 0 });
  const [mascotMood, setMascotMood] = useState<MascotMood>('idle');
  const [bubble, setBubble] = useState<{ text: string; n: number; targetId?: string } | null>(null);
  const options = useRef(new Map<string, HTMLElement>());

  const acts = useRef(0);
  const nextAct = (kind: AvatarAct['kind']): AvatarAct => ({ kind, n: ++acts.current });

  const taken = profiles.map((p) => p.name);
  const nameTaken = taken.some((other) => sameName(other, name));
  const canGoOn =
    step === 1
      ? animalId !== undefined
      : step === 2
        ? cleanName(name) !== '' && !nameTaken && !rolling
        : step === 3
          ? classNum !== undefined
          : step === PRIVACY_STEP
            ? privacy !== null
            : true; // optional steps

  const animal = animalId ? animalOf(animalId) : undefined;
  const heading = useRef<HTMLHeadingElement>(null);
  const firstStep = useRef(true);

  // Spoken tutor line & bubble
  function say(text: string, targetId?: string) {
    setBubble((old) => ({ text, n: (old?.n ?? 0) + 1, targetId }));
    at(1900, () => setBubble(null), 'bubble');
    cancel('prompt');
    speak(text);
  }

  function cheer(ms: number) {
    setMascotMood('happy');
    at(ms, () => setMascotMood('idle'), 'cheer');
  }

  useEffect(() => {
    const promptText = prompts[step - 1];
    if (!promptText) return;
    if (firstStep.current) {
      firstStep.current = false;
      at(350, () => speak(promptText), 'prompt');
    } else {
      heading.current?.focus();
      at(120, () => speak(promptText), 'prompt');
    }
  }, [step, at, speak]);

  function pickAnimal(id: string) {
    if (id === animalId) {
      setGridAct(nextAct('hop'));
      return;
    }
    setAnimalId(id);
    if (!typed) {
      setName(makeName(animalOf(id).name, taken));
    }
    setGridAct(nextAct('hop'));
    setGridMood('happy');
    at(1000, () => setGridMood('idle'), 'gridMood');
    cheer(1100);
    say(`Hi, ${animalOf(id).name}!`, id);
  }

  function surprise() {
    if (!animalId || rolling) return;
    setDice((d) => d + 1);
    setRolling(true);
    let shown = name;
    const roll = (left: number) => {
      shown =
        left === 0
          ? makeName(animalOf(animalId).name, taken, name)
          : `${adjectives[Math.floor(Math.random() * adjectives.length)]} ${animalOf(animalId).name}`;
      setName(shown);
      if (left > 0) {
        at(70, () => roll(left - 1), 'roll');
      } else {
        setRolling(false);
        setTyped(false);
        speak(shown);
        cheer(900);
      }
    };
    roll(6);
  }

  function pickClass(number: ClassNum) {
    setClassNum(number);
    setBooks((b) => b + 1);
    cheer(1000);
    say(`Class ${number}, I’m ready!`);
  }

  const [isLeaving, setIsLeaving] = useState(false);

  function back() {
    cancel('bubble');
    setBubble(null);
    if (step === 1) {
      if (isLeaving) return;
      setIsLeaving(true);
      window.setTimeout(() => {
        if (fromPicker) {
          navigate('/profiles', { state: { from: 'wizard' } });
        } else {
          navigate('/');
        }
      }, 250);
    } else {
      if (step === 3) setBooks(0);
      // Skipped the personal questions: back past the step that asks them.
      setStep(step === STYLE_STEP && privacy === 'skipped' ? PRIVACY_STEP : step - 1);
    }
  }

  async function next(event: FormEvent) {
    event.preventDefault();
    if (!canGoOn || saving || isLeaving) return;

    if (step < STEPS) {
      setStep(step === PRIVACY_STEP && privacy === 'skipped' ? STYLE_STEP : step + 1);
      return;
    }

    if (!animalId || !classNum) return;

    setSaving(true);
    cancel('bubble');
    setBubble(null);
    setIsLeaving(true);
    const skipped = privacy === 'skipped';
    try {
      const created = await addProfile({
        name: cleanName(name),
        animalId,
        classNum,
        interests: skipped ? [] : interests,
        hobbies: skipped ? [] : hobbies,
        favouriteGames: skipped ? [] : favouriteGames,
        moviePreferences: skipped ? [] : moviePreferences,
        explainStyle: style,
      });
      // The privacy answer, so "Before we start" is not shown again before the first chat.
      // What was not picked here the first chat asks: the style, and the hobbies if they agreed.
      replaceProfile(
        toUserProfile(
          await answerPrivacy(created.id, { version: POLICY_VERSION, choice: privacy ?? 'agreed' }),
        ),
      );
      window.setTimeout(() => {
        navigate('/chat', { state: { arrive: 'onboarding' } });
      }, 250);
    } catch {
      setSaving(false);
      setIsLeaving(false);
    }
  }

  return (
    <main
      className={[styles.onboarding, isLeaving && styles.leaving].filter(Boolean).join(' ')}
      style={{ '--stage-fit': fit } as CSSProperties}
      data-inspect="Onboarding"
    >
      <button
        type="button"
        className={`${styles.furniture} ${styles.back}`}
        onClick={back}
        aria-label="Back"
      >
        <ArrowLeft aria-hidden="true" />
      </button>

      <div className={`${styles.furniture} ${styles.progress}`}>
        <div className={styles.pips} aria-hidden="true">
          {pips.map((pip) => (
            <span key={pip} className={styles.pip}>
              <span
                className={[styles.pipFill, step >= pip && styles.pipOn].filter(Boolean).join(' ')}
              />
            </span>
          ))}
        </div>
        <p className="visually-hidden" id={stepId}>
          Step {step} of {STEPS}
        </p>
      </div>

      <header className={`${styles.furniture} ${styles.header}`}>
        <h1
          key={step}
          className={styles.title}
          tabIndex={-1}
          ref={heading}
          aria-describedby={stepId}
        >
          {titles[step - 1]}
        </h1>
        {step === 1 && (
          <p className={styles.intro}>Let&rsquo;s make your profile. It takes a few steps</p>
        )}
        {step === 2 && <p className={styles.intro}>This is what I will call you</p>}
        {step === PRIVACY_STEP && (
          <p className={styles.intro}>Here is what happens to what you tell me</p>
        )}
        {step === ENJOY_STEP && (
          <p className={styles.intro}>I use it for examples. You can skip this</p>
        )}
        {step === STYLE_STEP && <p className={styles.intro}>You can skip this too</p>}
      </header>

      <form id="create-profile-form" className={styles.form} onSubmit={next}>
        {step === 1 && (
          <div className={styles.animals} role="group" aria-label="Avatars">
            {animals.map((option, index) => {
              const picked = option.id === animalId;
              return (
                <AvatarOption
                  key={option.id}
                  ref={(el: HTMLButtonElement | null) => {
                    if (el) options.current.set(option.id, el);
                    else options.current.delete(option.id);
                  }}
                  className={styles.option}
                  style={{ '--index': index } as CSSProperties}
                  animal={option}
                  selected={picked}
                  mood={picked ? gridMood : 'idle'}
                  act={picked ? gridAct : undefined}
                  gaze={{ ampX: 4, ampY: 3.5, reach: 220, active: true }}
                  tabIndex={0}
                  onClick={() => pickAnimal(option.id)}
                />
              );
            })}
          </div>
        )}

        {step === 2 && (
          <div className={styles.nameStep} key="name">
            <div className={styles.nameRow}>
              <NameInput
                value={name}
                error={
                  nameTaken ? 'Someone on this laptop already has this name.' : undefined
                }
                onChange={(event) => {
                  setName(event.target.value);
                  setTyped(true);
                }}
              />
              <Button
                variant="ghost"
                className={styles.surprise}
                icon={
                  <Dices
                    aria-hidden="true"
                    style={{ transform: `rotate(${dice * 360}deg)` }}
                  />
                }
                onClick={surprise}
              >
                Surprise Me
              </Button>
            </div>
          </div>
        )}

        {step === 3 && (
          <div className={styles.classStep} key="class">
            <div className={styles.classes} role="group" aria-label="Class">
              {classNums.map((number) => (
                <ClassChip
                  key={number}
                  classNum={number}
                  selected={number === classNum}
                  onClick={() => pickClass(number)}
                />
              ))}
            </div>
            <p className={`caption ${styles.helper}`}>Your teacher can change this later</p>
          </div>
        )}

        {step === PRIVACY_STEP && (
          <div className={styles.privacyStep} key="privacy">
            {/* Only the points scroll: the choice stays in view above the mascot. */}
            <div className={styles.privacyScroll}>
              <PrivacyPoints />
            </div>
            <PrivacyChoices
              value={privacy}
              onPick={(choice) => {
                setPrivacy(choice);
                if (choice === 'agreed') cheer(900);
              }}
            />
          </div>
        )}

        {step === ENJOY_STEP && (
          <div className={styles.preferencesStep} key="preferences">
            <PersonalizationChoices
              interests={interests}
              hobbies={hobbies}
              favouriteGames={favouriteGames}
              moviePreferences={moviePreferences}
              onChangeInterests={setInterests}
              onChangeHobbies={setHobbies}
              onChangeFavouriteGames={setFavouriteGames}
              onChangeMoviePreferences={setMoviePreferences}
            />
          </div>
        )}

        {step === STYLE_STEP && (
          <div className={styles.aboutStep} key="style">
            <StyleChoices
              value={style}
              onPick={(picked) => {
                setStyle(picked === style ? null : picked);
                if (picked !== style) cheer(900);
              }}
            />
            <p className={`caption ${styles.helper}`}>You can change these later in About me</p>
          </div>
        )}
      </form>

      {/* Mascot & Seated Avatar Stage at bottom */}
      <div className={styles.mascotStage}>
        {animal && step > 1 && (
          <div className={styles.seatedHead} key={step}>
            <Figure animal={animal} badge={false} />
          </div>
        )}
        <Mascot
          tone="purple"
          face={true}
          mood={mascotMood}
          pose={step > 1 ? 'seated' : 'none'}
          className={styles.mascotImg}
        />
        {step === 3 && books > 0 && (
          <ClassBooks classNum={classNum} shown={step === 3 && books > 0} bump={books} />
        )}
      </div>

      {/* Next / Start Learning on the mascot's body */}
      <button
        type="submit"
        form="create-profile-form"
        className={[styles.next, canGoOn && !saving && styles.nextOn].filter(Boolean).join(' ')}
        disabled={!canGoOn || saving}
      >
        {step === STEPS
          ? 'Start Learning'
          : step === ENJOY_STEP
            ? (hasPreferences ? 'Continue' : 'Skip')
            : 'Next'}
        <ArrowRight aria-hidden="true" />
      </button>

      {bubble && (
        <SpeechBubble
          key={bubble.n}
          className={styles.bubble}
          style={
            step === 1 && bubble.targetId && options.current.get(bubble.targetId)
              ? (() => {
                  const targetEl = options.current.get(bubble.targetId!);
                  if (!targetEl) return undefined;
                  const rect = targetEl.getBoundingClientRect();
                  return {
                    position: 'fixed' as const,
                    left: `${rect.left + rect.width * 0.65}px`,
                    top: `${rect.top - 24}px`,
                    bottom: 'auto',
                    height: 'auto',
                    zIndex: 30,
                  };
                })()
              : undefined
          }
        >
          {bubble.text}
        </SpeechBubble>
      )}
    </main>
  );
}

/** Step 4's choice, picked and then confirmed with Next. In the words "Before we start" uses
 * (PERSONAL_QUESTIONS), so the two screens cannot drift apart again (#49). */
export function PrivacyChoices({
  value,
  onPick,
}: {
  value: PrivacyChoice | null;
  onPick: (choice: PrivacyChoice) => void;
}) {
  return (
    <>
      <div className={styles.privacyChoices} role="group" aria-label="Personal questions">
        <Button
          variant={value === 'agreed' ? 'primary' : 'ghost'}
          aria-pressed={value === 'agreed'}
          onClick={() => onPick('agreed')}
        >
          {PERSONAL_QUESTIONS.agree}
        </Button>
        <Button
          variant={value === 'skipped' ? 'primary' : 'ghost'}
          aria-pressed={value === 'skipped'}
          onClick={() => onPick('skipped')}
        >
          {PERSONAL_QUESTIONS.skip}
        </Button>
      </div>
      <p className={`caption ${styles.helper} ${styles.privacyNote}`}>{PERSONAL_QUESTIONS.note}</p>
    </>
  );
}
