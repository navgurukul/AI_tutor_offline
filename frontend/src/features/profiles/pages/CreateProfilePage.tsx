import { ArrowLeft, ArrowRight, Dices } from 'lucide-react';
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
  type RefObject,
} from 'react';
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
import { ExplainGroup, PersonalizationChoices } from '../../practice/AboutChoices';
import { answerPrivacy } from '../../../api/endpoints/privacy';
import PrivacyChoices, { type PrivacyChoice } from '../../privacy/PrivacyChoices';
import PrivacyPoints from '../../privacy/PrivacyPoints';
import { POLICY_VERSION } from '../../privacy/policy';
import { toUserProfile } from '../profileApi';
import { useProfileStore } from '../profileStore';
import { classNums, type ClassNum, type ExplainStyle } from '../profileTypes';
import styles from './CreateProfilePage.module.css';

const titles = [
  'Choose Your Avatar',
  'Pick a Name',
  'Pick Your Class',
  'Before We Start',
  'Tell Me About You',
];
const prompts = [
  'Choose your avatar.',
  'Pick a name. This is what I will call you.',
  'Pick your class.',
  'Before we start, here is what happens to what you tell me.',
  'How should I explain, and what do you enjoy? Pick any, or skip.',
];
// Step 4 is the privacy points, answered with one tap: agreeing goes on to the personal questions
// (how to explain, what they enjoy) on one screen, which can be skipped too: the mascot then asks
// for them over My Preferences in the chat (PreferencesNudge). Exploring first makes the profile
// there and then, and nothing asks for them (privacy policy, "Your choices"; #32).
const PRIVACY_STEP = 4;
const ABOUT_STEP = 5;
const STEPS = titles.length;
// Space kept between a step's last line and the top of the seated avatar, when the mascot sinks.
const SINK_GAP = 24;
// At its lowest the mascot still shows its eyes and smile: the face ends about this far down its
// height (viewBox 428 tall, face to y 190, a little room under it).
const FACE_BOTTOM = 205 / 428;

/**
 * How far the mascot sinks so it clears the step's content, and the space the step keeps free under
 * it (floor) so it never runs behind the mascot at its lowest. No sink when the content ends well
 * above the seated avatar, more on a short screen or a big zoom, down to where only the avatar and
 * the mascot's face show; past that the step scrolls. Measured from layout, not from the moving
 * mascot, on each step and whenever the content or the window changes.
 */
function useMascotSink(
  step: number | null,
  content: RefObject<HTMLElement | null>,
  stage: RefObject<HTMLElement | null>,
  head: RefObject<HTMLElement | null>,
): { sink: number; floor: number } {
  const [sink, setSink] = useState(0);
  const [floor, setFloor] = useState(0);
  useLayoutEffect(() => {
    const el = content.current;
    if (step === null || !el) {
      setSink(0);
      return;
    }
    const measure = () => {
      const box = stage.current;
      if (!box) return;
      // Layout positions: offsetTop and offsetHeight leave the stage's transform out.
      const stageTop = window.innerHeight - box.offsetHeight;
      const top = stageTop + (head.current?.offsetTop ?? 0);
      const lowest = box.offsetHeight * (1 - FACE_BOTTOM);
      // Where the avatar's top is with the mascot at its lowest, and the room left under it.
      setFloor(Math.round(window.innerHeight - (top + lowest) + SINK_GAP));
      const need = el.getBoundingClientRect().bottom + SINK_GAP - top;
      setSink(Math.round(Math.min(Math.max(need, 0), lowest)));
    };
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    // Again once the step has faded in, as it rises into place.
    el.addEventListener('animationend', measure);
    window.addEventListener('resize', measure);
    return () => {
      watch.disconnect();
      el.removeEventListener('animationend', measure);
      window.removeEventListener('resize', measure);
    };
  }, [step, content, stage, head]);
  return { sink, floor };
}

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
  const lastStep = privacy === 'skipped' ? PRIVACY_STEP : STEPS;
  const pips = Array.from({ length: lastStep }, (_, i) => i + 1);

  const [rolling, setRolling] = useState(false);
  const [dice, setDice] = useState(0);
  const [books, setBooks] = useState(0);
  const [gridMood, setGridMood] = useState<'idle' | 'happy'>('idle');
  const [gridAct, setGridAct] = useState<AvatarAct>({ kind: 'hop', n: 0 });
  const [mascotMood, setMascotMood] = useState<MascotMood>('idle');
  const [bubble, setBubble] = useState<{ text: string; n: number; targetId?: string } | null>(null);
  const options = useRef(new Map<string, HTMLElement>());
  const stepBox = useRef<HTMLDivElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const seated = useRef<HTMLDivElement>(null);
  const sinks = step === PRIVACY_STEP || step === ABOUT_STEP;
  const { sink, floor } = useMascotSink(sinks ? step : null, stepBox, stage, seated);

  const acts = useRef(0);
  const nextAct = (kind: AvatarAct['kind']): AvatarAct => ({ kind, n: ++acts.current });

  // Something picked on "Tell me about you": Start Learning keeps it; with nothing, only Skip.
  const picked =
    style !== null ||
    interests.length > 0 ||
    hobbies.length > 0 ||
    favouriteGames.length > 0 ||
    moviePreferences.length > 0;

  const taken = profiles.map((p) => p.name);
  const nameTaken = taken.some((other) => sameName(other, name));
  const canGoOn =
    step === 1
      ? animalId !== undefined
      : step === 2
        ? cleanName(name) !== '' && !nameTaken && !rolling
        : step === 3
          ? classNum !== undefined
          : step === ABOUT_STEP && picked; // the privacy step goes on from its own two buttons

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

  function next(event: FormEvent) {
    event.preventDefault();
    if (!canGoOn || saving || isLeaving) return;
    if (step + 1 === PRIVACY_STEP) {
      // Its mascot sinks: a bubble left from the class step would sit over the points.
      cancel('bubble');
      setBubble(null);
    }
    if (step < PRIVACY_STEP) setStep(step + 1);
    else if (step === ABOUT_STEP) void finish('agreed', true);
  }

  // One tap on "Before we start": I'm in goes on to the personal questions; exploring first
  // makes the profile now.
  function answer(choice: PrivacyChoice) {
    if (saving || isLeaving) return;
    setPrivacy(choice);
    if (choice === 'agreed') {
      cheer(900);
      setStep(ABOUT_STEP);
    } else {
      void finish('skipped', false);
    }
  }

  // Makes the profile and goes to the chat. What was picked on "Tell me about you" is kept only
  // when they go on with it, not when they skip it or explore first.
  async function finish(choice: PrivacyChoice, keep: boolean) {
    if (!animalId || !classNum) return;

    setSaving(true);
    cancel('bubble');
    setBubble(null);
    setIsLeaving(true);
    try {
      const created = await addProfile({
        name: cleanName(name),
        animalId,
        classNum,
        interests: keep ? interests : [],
        hobbies: keep ? hobbies : [],
        favouriteGames: keep ? favouriteGames : [],
        moviePreferences: keep ? moviePreferences : [],
        explainStyle: keep ? style : null,
      });
      // The privacy answer, so "Before we start" is not shown again before the first chat.
      // What was not picked here the sidebar mascot asks over My Preferences, if they agreed.
      replaceProfile(
        toUserProfile(await answerPrivacy(created.id, { version: POLICY_VERSION, choice })),
      );
      window.setTimeout(() => {
        navigate('/chat', { state: { arrive: 'onboarding' } });
      }, 250);
    } catch {
      setSaving(false);
      setIsLeaving(false);
    }
  }

  // Next, under the step's choice (40px below it), not on the mascot.
  const nextButton = (
    <button
      type="submit"
      className={[styles.next, canGoOn && !saving && styles.nextOn].filter(Boolean).join(' ')}
      disabled={!canGoOn || saving}
    >
      Next
      <ArrowRight aria-hidden="true" />
    </button>
  );

  return (
    <main
      className={[styles.onboarding, isLeaving && styles.leaving].filter(Boolean).join(' ')}
      style={{ '--stage-fit': fit, '--sink-floor': `${floor}px` } as CSSProperties}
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
          Step {step} of {lastStep}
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
        {step === ABOUT_STEP && (
          <p className={styles.intro}>I use it for examples. Pick any, or skip</p>
        )}
      </header>

      <form id="create-profile-form" className={styles.form} onSubmit={next}>
        {step === 1 && (
          <div className={styles.stepColumn} key="avatar">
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
            {nextButton}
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
            {nextButton}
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
            {nextButton}
          </div>
        )}

        {step === PRIVACY_STEP && (
          <div className={styles.privacyStep} key="privacy" ref={stepBox}>
            {/* Only the points scroll, on a short screen: the choice always shows. */}
            <div className={styles.privacyScroll}>
              <PrivacyPoints centered />
            </div>
            <PrivacyChoices busy={saving ? privacy : null} onPick={answer} />
          </div>
        )}

        {step === ABOUT_STEP && (
          <div className={styles.aboutStep} key="about" ref={stepBox}>
            {/* Only this scrolls, and only on a short screen, fading out above the buttons. */}
            <div className={styles.aboutScroll}>
              <ExplainGroup
                value={style}
                onPick={(picked) => {
                  setStyle(picked === style ? null : picked);
                  if (picked !== style) cheer(900);
                }}
              />
              <PersonalizationChoices
                interests={interests}
                hobbies={hobbies}
                favouriteGames={favouriteGames}
                moviePreferences={moviePreferences}
                onChangeInterests={setInterests}
                onChangeHobbies={setHobbies}
                onChangeFavouriteGames={setFavouriteGames}
                onChangeMoviePreferences={setMoviePreferences}
                className={styles.aboutGroups}
              />
              <p className={`caption ${styles.helper}`}>You can change these later in My Preferences</p>
            </div>
            <div className={styles.aboutActions}>
              <Button
                variant="text"
                disabled={saving}
                onClick={() => void finish('agreed', false)}
              >
                Skip
              </Button>
              <Button type="submit" busy={saving} disabled={!picked}>
                Start Learning
                <ArrowRight aria-hidden="true" />
              </Button>
            </div>
          </div>
        )}
      </form>

      {/* Mascot & Seated Avatar Stage at bottom */}
      {/* On "Before we start" and "Tell me about you" the mascot sinks just enough to clear what
          is there (useMascotSink); on the avatar step it sits a little lower too. */}
      <div
        ref={stage}
        className={[
          styles.mascotStage,
          step === 1 && styles.mascotDown,
          sinks && styles.mascotSunk,
        ]
          .filter(Boolean)
          .join(' ')}
        style={sinks ? ({ '--mascot-sink': `${sink}px` } as CSSProperties) : undefined}
      >
        {animal && step > 1 && (
          <div className={styles.seatedHead} key={step} ref={seated}>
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
