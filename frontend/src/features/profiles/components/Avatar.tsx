import { useId, useRef, type ComponentPropsWithRef, type CSSProperties } from 'react';
import { rig, type Animal, type Part } from '../../../shared/utils/animals';
import { useGaze, type GazeOptions } from '../../../shared/hooks/useGaze';
import styles from './Avatar.module.css';

export type AvatarMood = 'idle' | 'happy' | 'worried' | 'sleepy'
// A one-shot movement. `n` counts them: each new number plays it once more.
export type AvatarAct = { kind: 'hop' | 'tap' | 'nod' | 'wiggle'; n: number }

// The same small number for the same avatar, every time.
function seed(id: string) {
  let hash = 0
  for (const letter of id) hash = (hash * 31 + letter.charCodeAt(0)) % 997
  return hash / 997
}

// Each avatar blinks on its own clock (3.8 to 6.2 s) from its own point in
// the loop, so a row of them never blinks together (MOTION.md 4.4).
const blinkOf = (id: string): CSSProperties => ({
  animationDuration: `${(3800 + seed(id) * 2400).toFixed(0)}ms`,
  animationDelay: `${(-seed(id + 'b') * 4000).toFixed(0)}ms`,
})

function Parts({ parts }: { parts: Part[] }) {
  return parts.map((part, index) => (
    <path
      key={index}
      d={part.d}
      fill={part.fill}
      stroke={part.stroke}
      strokeWidth={part.strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  ))
}

export type FigureProps = {
  animal: Animal
  // A badge is cut to a circle on its tint, so the body peeks up from the
  // bottom of the circle. Standing, it has no circle and its flat base
  // stands on whatever is under it (MOTION.md 4.2).
  badge?: boolean
  mood?: AvatarMood
  act?: AvatarAct
  gaze?: GazeOptions
}

// The drawing itself: a small mound in the mascot's shape plus the animal's
// own parts, in the rig's draw order (MOTION.md 4.1).
export function Figure({ animal, badge = true, mood = 'idle', act, gaze }: FigureProps) {
  const clip = useId();
  const eyes = useRef<SVGGElement>(null);
  useGaze(eyes, {
    ampX: 4,
    ampY: 3.5,
    reach: 220,
    active: true,
    ...gaze,
    ...(gaze?.active !== undefined ? { active: gaze.active } : {}),
  });
  const { left, right, glints, happy, sleepy } = rig.eyes
  const actClass = act && act.n > 0 ? styles[`${act.kind}${act.n % 2 ? 'A' : 'B'}`] : ''

  const drawing = (
    <g className={styles.lift}>
      <g className={`${styles.body} ${actClass}`}>
        <Parts parts={animal.behindBody} />
        <path d={rig.body} fill={animal.body} />
        <Parts parts={animal.underEyes} />
        <g className={styles.gaze} ref={eyes}>
          <g className={styles.worry}>
            <g className={styles.eyesOpen} style={blinkOf(animal.id)}>
              {[left, right].map((eye) => (
                <rect key={eye.x} x={eye.x} y={eye.y} width={eye.w} height={eye.h} rx={eye.rx} fill={animal.eye} />
              ))}
              {glints.map((glint) => (
                <circle key={glint.cx} cx={glint.cx} cy={glint.cy} r={glint.r} fill={animal.glint} />
              ))}
            </g>
          </g>
          <path className={styles.eyesHappy} d={happy} fill="none" stroke={animal.eye} strokeWidth="3.6" strokeLinecap="round" />
          <path className={styles.eyesSleepy} d={sleepy} fill="none" stroke={animal.eye} strokeWidth="3.6" strokeLinecap="round" />
        </g>
        <Parts parts={animal.overEyes} />
        {animal.mouth && <path className={styles.smile} d={animal.mouth} fill="none" stroke={animal.mouthColor} strokeWidth="3.2" strokeLinecap="round" />}
        {animal.grin && (
          <path className={styles.grin} d={animal.grin} fill={animal.mouthColor} stroke={animal.mouthColor} strokeWidth="2" strokeLinejoin="round" />
        )}
      </g>
    </g>
  )

  return (
    <svg className={[styles.figure, mood !== 'idle' && styles[mood]].filter(Boolean).join(' ')} viewBox={rig.viewBox} aria-hidden="true">
      {badge ? (
        <>
          <clipPath id={clip}>
            <circle cx="60" cy="60" r="60" />
          </clipPath>
          <circle cx="60" cy="60" r="60" fill={animal.tint} />
          <g clipPath={`url(#${clip})`}>{drawing}</g>
        </>
      ) : (
        drawing
      )}
    </svg>
  )
}

type AvatarProps = Omit<FigureProps, 'badge'> & {
  size?: 'sm' | 'lg'
  standing?: boolean
  className?: string
}

export function Avatar({ animal, size = 'lg', standing = false, mood, act, gaze, className }: AvatarProps) {
  return (
    <span className={[styles.avatar, styles[size], className].filter(Boolean).join(' ')} aria-hidden="true" data-inspect="Avatar">
      <Figure animal={animal} badge={!standing} mood={mood} act={act} gaze={gaze} />
    </span>
  )
}

type OptionProps = ComponentPropsWithRef<'button'> & {
  animal: Animal
  selected?: boolean
  mood?: AvatarMood
  act?: AvatarAct
  gaze?: GazeOptions
}

// One avatar in the "Choose your avatar" grid, with its name under it.
export function AvatarOption({ animal, selected = false, mood, act, gaze, className, type = 'button', ...rest }: OptionProps) {
  const classes = [styles.option, selected && styles.selected, className].filter(Boolean).join(' ')
  return (
    <button type={type} className={classes} aria-label={animal.name} aria-pressed={selected} data-inspect="AvatarOption" {...rest}>
      <span className={styles.ring} aria-hidden="true" />
      <span className={styles.optionFigure}>
        <Figure animal={animal} mood={mood} act={act} gaze={gaze} />
      </span>
      <span className={`body-s ${styles.name}`} aria-hidden="true">
        {animal.name}
      </span>
    </button>
  )
}
