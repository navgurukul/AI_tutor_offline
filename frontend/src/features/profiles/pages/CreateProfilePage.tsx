import { ArrowLeft, Dices } from 'lucide-react';
import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import Button from '../../../shared/components/Button';
import Card from '../../../shared/components/Card';
import StatusBanner from '../../../shared/components/StatusBanner';
import { toProblem } from '../../../api/http';
import type { Problem } from '../../../api/types';
import { ClassChip } from '../../../shared/components/Chip';
import { animalOf, animals } from '../../../shared/utils/animals';
import { cleanName, makeName, sameName } from '../../../shared/utils/names';
import { Avatar, AvatarOption } from '../components/Avatar';
import NameInput from '../components/NameInput';
import { useProfileStore } from '../profileStore';
import { classNums, type ClassNum } from '../profileTypes';
import styles from './CreateProfilePage.module.css';
import screen from './Screen.module.css';

const titles = ['Choose your avatar', 'Pick a name', 'Pick your class'];

export default function CreateProfilePage() {
  const { profiles, addProfile } = useProfileStore();
  const navigate = useNavigate();
  const stepId = useId();

  const [fromPicker] = useState(profiles.length > 0);
  const [step, setStep] = useState(1);
  const [animalId, setAnimalId] = useState<string>();
  const [name, setName] = useState('');
  const [typed, setTyped] = useState(false);
  const [classNum, setClassNum] = useState<ClassNum>();
  // What the backend said when making the profile failed, such as PROFILE_NAME_TAKEN.
  const [error, setError] = useState<Problem | null>(null);
  const [saving, setSaving] = useState(false);

  const taken = profiles.map((p) => p.name);
  const nameTaken = taken.some((other) => sameName(other, name));
  const canGoOn =
    step === 1
      ? animalId !== undefined
      : step === 2
        ? cleanName(name) !== '' && !nameTaken
        : classNum !== undefined;

  const heading = useRef<HTMLHeadingElement>(null);
  const firstStep = useRef(true);

  useEffect(() => {
    if (firstStep.current) {
      firstStep.current = false;
    } else {
      heading.current?.focus();
    }
  }, [step]);

  function pickAnimal(id: string) {
    if (id === animalId) return;
    setAnimalId(id);
    if (!typed) {
      setName(makeName(animalOf(id).name, taken));
    }
  }

  function surprise() {
    if (!animalId) return;
    setName(makeName(animalOf(animalId).name, taken, name));
    setTyped(false);
  }

  function back() {
    if (step === 1) {
      if (fromPicker) {
        navigate('/profiles');
      } else {
        navigate('/');
      }
    } else {
      setStep(step - 1);
    }
  }

  async function next(event: FormEvent) {
    event.preventDefault();
    if (!canGoOn || saving) return;

    if (step < 3) {
      setStep(step + 1);
      return;
    }

    if (!animalId || !classNum) return;

    setError(null);
    setSaving(true);
    try {
      await addProfile({
        name: cleanName(name),
        animalId,
        classNum,
      });
    } catch (err) {
      setError(toProblem(err));
      return;
    } finally {
      setSaving(false);
    }

    navigate('/chat', { replace: true });
  }

  return (
    <main className={screen.centred}>
      <Card className={styles.card}>
        <form className={styles.form} onSubmit={next}>
          <header className={styles.header}>
            <p className={`caption ${styles.step}`} id={stepId}>
              Step {step} of 3
            </p>
            <h1 className="h2" tabIndex={-1} ref={heading} aria-describedby={stepId}>
              {titles[step - 1]}
            </h1>
            {step === 1 && (
              <p className={`text ${styles.intro}`}>
                Let&rsquo;s make your profile. It takes three steps.
              </p>
            )}
          </header>

          <div className={styles.body} key={step}>
            {step === 1 && (
              <div className={styles.animals} role="group" aria-label="Animals">
                {animals.map((animal) => (
                  <AvatarOption
                    key={animal.id}
                    animal={animal}
                    selected={animal.id === animalId}
                    onClick={() => pickAnimal(animal.id)}
                  />
                ))}
              </div>
            )}

            {step === 2 && animalId && (
              <>
                <Avatar animal={animalOf(animalId)} />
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
                  icon={<Dices aria-hidden="true" />}
                  onClick={surprise}
                >
                  Surprise Me
                </Button>
              </>
            )}

            {step === 3 && (
              <>
                <div className={styles.classes} role="group" aria-label="Class">
                  <div className={styles.classRow}>
                    {classNums.slice(0, 3).map((number) => (
                      <ClassChip
                        key={number}
                        selected={number === classNum}
                        onClick={() => setClassNum(number)}
                      >
                        Class {number}
                      </ClassChip>
                    ))}
                  </div>
                  <div className={styles.classRow}>
                    {classNums.slice(3).map((number) => (
                      <ClassChip
                        key={number}
                        selected={number === classNum}
                        onClick={() => setClassNum(number)}
                      >
                        Class {number}
                      </ClassChip>
                    ))}
                  </div>
                </div>
                <p className={`caption ${styles.helper}`}>
                  Your teacher can change this later.
                </p>
              </>
            )}
          </div>

          {error && (
            <StatusBanner tone="error">
              {error.detail}
              {error.hint ? ` ${error.hint}` : ''}
            </StatusBanner>
          )}

          <div className={styles.actions}>
            <Button variant="outline" icon={<ArrowLeft aria-hidden="true" />} onClick={back}>
              Back
            </Button>
            <Button type="submit" disabled={!canGoOn} busy={saving}>
              {step === 3 ? 'Start Learning' : 'Next'}
            </Button>
          </div>
        </form>
      </Card>
    </main>
  );
}
