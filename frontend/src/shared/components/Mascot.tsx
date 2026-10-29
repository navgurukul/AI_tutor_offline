import { useRef } from 'react';
import { useGaze, type GazeOptions } from '../hooks/useGaze';
import styles from './Mascot.module.css';

export type MascotMood = 'idle' | 'happy' | 'worried'
export type MascotPose = 'none' | 'listening' | 'thinking' | 'speaking' | 'seated'

type Props = {
  // White on the purple Welcome, purple everywhere else.
  tone?: 'purple' | 'white'
  // Off while the mascot is the Welcome background. Turning it on plays the
  // face reveal (MOTION.md 3.5).
  face?: boolean
  mood?: MascotMood
  pose?: MascotPose
  isSpeaking?: boolean
  speaking?: boolean
  // Counts landings: each new number plays the squash once.
  land?: number
  // Eyes that follow the pointer or look at a point. Leave out or pass true
  // for default pointer tracking. Pass false to disable.
  gaze?: Omit<GazeOptions, 'area'> | boolean
  className?: string
}

const DEFAULT_GAZE: Omit<GazeOptions, 'area'> = {
  ampX: 18,
  ampY: 14,
  reach: 380,
  near: 280,
  active: true,
}

// The tutor: one wide purple mound with a tuft of three strands, drawn from
// MOTION.md 3.1. The body runs past the bottom of its box on purpose, so
// whatever holds it can cut it off and it always rises from an edge.
export default function Mascot({
  tone = 'purple',
  face = true,
  mood = 'idle',
  pose = 'none',
  isSpeaking = false,
  speaking = false,
  land = 0,
  gaze,
  className,
}: Props) {
  const eyes = useRef<SVGGElement>(null)
  const gazeOptions = gaze === false ? undefined : typeof gaze === 'object' ? gaze : DEFAULT_GAZE
  useGaze(eyes, {
    ampX: 18,
    ampY: 14,
    reach: 380,
    ...gazeOptions,
    active: Boolean(gazeOptions) && face && gazeOptions?.active !== false,
  })

  const speakingActive = Boolean(isSpeaking || speaking || pose === 'speaking')
  const effectivePose = speakingActive ? 'speaking' : pose
  // When speaking, eyes strictly stay in their default open/idle state
  const effectiveMood = speakingActive && mood === 'happy' ? 'idle' : mood

  const classes = [
    styles.mascot,
    tone === 'white' && styles.white,
    face && styles.faceOn,
    effectiveMood !== 'idle' && styles[effectiveMood],
    effectivePose !== 'none' && styles[effectivePose],
    speakingActive && styles.speaking,
    className,
  ]
    .filter(Boolean)
    .join(' ')
  // Two names for the same squash, so the next landing always plays.
  const landing = land > 0 ? (land % 2 ? styles.landA : styles.landB) : ''

  return (
    <svg className={classes} viewBox="0 0 1086 428" aria-hidden="true" data-inspect="Mascot">
      <g className={styles.breathe}>
        <g className={`${styles.pose} ${landing}`}>
          <g className={styles.strands} fill="none" strokeWidth="14" strokeLinecap="round">
            <path className={`${styles.strand} ${styles.s1}`} d="M528 68 C518 46 510 38 494 30" />
            <path className={`${styles.strand} ${styles.s2}`} d="M544 64 C544 44 548 30 554 18" />
            <path className={`${styles.strand} ${styles.s3}`} d="M560 68 C572 48 582 42 598 38" />
          </g>
          <path className={styles.body} d="M110 440 C180 404 250 320 318 214 C378 120 462 62 556 60 C650 60 730 116 792 210 C856 312 926 404 990 440 Z" />
          <g className={styles.specks}>
            <circle cx="262" cy="336" r="9" />
            <circle cx="296" cy="388" r="6" />
            <circle cx="352" cy="232" r="5" />
            <circle cx="352" cy="316" r="4" />
            <circle cx="812" cy="316" r="8" />
            <circle cx="846" cy="372" r="5" />
            <circle cx="770" cy="398" r="7" />
            <circle cx="690" cy="142" r="5" />
            <circle cx="420" cy="160" r="5" />
            <circle cx="736" cy="232" r="4" />
          </g>
          <g className={styles.face}>
            <g className={styles.gaze} ref={eyes}>
              <g className={styles.worry}>
                <g className={styles.eyesOpen} style={speakingActive ? { opacity: 1 } : undefined}>
                  <rect x="501" y="120" width="22" height="38" rx="11" fill="var(--ink)" />
                  <circle cx="508" cy="129" r="4" fill="var(--white)" />
                  <rect x="563" y="120" width="22" height="38" rx="11" fill="var(--ink)" />
                  <circle cx="570" cy="129" r="4" fill="var(--white)" />
                </g>
              </g>
              {!speakingActive && (
                <path
                  className={styles.eyesHappy}
                  d="M499 144 Q512 124 525 144 M561 144 Q574 124 587 144"
                  fill="none"
                  stroke="var(--ink)"
                  strokeWidth="8"
                  strokeLinecap="round"
                />
              )}
            </g>
            <path className={styles.smile} d="M525 182 Q543 196 561 182" fill="none" stroke="var(--ink)" strokeWidth="7" strokeLinecap="round" />
            <path className={styles.grin} d="M522 178 Q543 210 564 178 Z" fill="var(--ink)" stroke="var(--ink)" strokeWidth="4" strokeLinejoin="round" />
            <ellipse className={styles.talk} cx="543" cy="190" rx="12" ry="10" fill="var(--ink)" />
          </g>
        </g>
      </g>
    </svg>
  )
}
