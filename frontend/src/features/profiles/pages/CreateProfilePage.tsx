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
import { useProfileStore } from '../profileStore';
import { classNums, type ClassNum } from '../profileTypes';
import styles from './CreateProfilePage.module.css';

const titles = ['Choose Your Avatar', 'Pick a Name', 'Pick Your Class'];
const prompts = [
  'Choose your avatar.',
  'Pick a name. This is what I will call you.',
  'Pick your class.',
];

export default function CreateProfilePage() {
  const { profiles, addProfile } = useProfileStore();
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
  const [saving, setSaving] = useState(false);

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
        : classNum !== undefined;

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
      setStep(step - 1);
    }
  }

  async function next(event: FormEvent) {
    event.preventDefault();
    if (!canGoOn || saving || isLeaving) return;

    if (step < 3) {
      setStep(step + 1);
      return;
    }

    if (!animalId || !classNum) return;

    setSaving(true);
    cancel('bubble');
    setBubble(null);
    setIsLeaving(true);
    try {
      await addProfile({
        name: cleanName(name),
        animalId,
        classNum,
      });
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
          {[1, 2, 3].map((pip) => (
            <span key={pip} className={styles.pip}>
              <span
                className={[styles.pipFill, step >= pip && styles.pipOn].filter(Boolean).join(' ')}
              />
            </span>
          ))}
        </div>
        <p className="visually-hidden" id={stepId}>
          Step {step} of 3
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
          <p className={styles.intro}>Let&rsquo;s make your profile. It takes three steps</p>
        )}
        {step === 2 && <p className={styles.intro}>This is what I will call you</p>}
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
        {step === 3 ? 'Start Learning' : 'Next'}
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
