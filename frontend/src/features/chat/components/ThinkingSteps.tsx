import type { ThinkingStep as StoreThinkingStep, StepKind } from '../chatTypes';
import styles from './ThinkingSteps.module.css';

export type { StepKind };
export type ThinkingStep = StoreThinkingStep;

type Props = {
  // Only the finished steps and the current one. Upcoming steps are not shown.
  steps: ThinkingStep[];
  // After 10 seconds of waiting: a line that keeps the student's spirits up.
  slow?: boolean;
};

// The working-step icons (MOTION.md 5.9): coloured, 24, and moving while
// their step is the current one. Coloured on purpose: the one exception to
// outline icons (style-tokens 7).
function StepIcon({ kind }: { kind: StepKind }) {
  if (kind === 'ready') {
    // A speech bubble with three dots bouncing.
    return (
      <svg className={styles.anim} viewBox="0 0 24 24" aria-hidden="true">
        <path
          d="M4 5h16a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H10l-5 4v-4H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z"
          fill="var(--purple-tint)"
          stroke="var(--purple)"
          strokeWidth="1.6"
          strokeLinejoin="round"
        />
        <circle className={styles.dot} cx="8" cy="11.5" r="1.6" fill="var(--purple)" />
        <circle className={styles.dot} cx="12" cy="11.5" r="1.6" fill="var(--pink)" />
        <circle className={styles.dot} cx="16" cy="11.5" r="1.6" fill="var(--orange)" />
      </svg>
    );
  }
  if (kind === 'search') {
    // An open book with a magnifier sliding across it.
    return (
      <svg className={styles.anim} viewBox="0 0 24 24" aria-hidden="true">
        <path
          d="M2 6c3-1.4 6.5-1.4 10 .6 3.5-2 7-2 10-.6v12c-3-1.4-6.5-1.4-10 .6-3.5-2-7-2-10-.6z"
          fill="var(--blue-tint)"
          stroke="var(--blue)"
          strokeWidth="1.6"
          strokeLinejoin="round"
        />
        <path d="M12 6.6v12" stroke="var(--blue)" strokeWidth="1.4" />
        <g className={styles.magnifier}>
          <circle cx="12" cy="11" r="4" fill="var(--on-dark-strong)" stroke="var(--orange)" strokeWidth="2" />
          <path d="M15 14l3.5 3.5" stroke="var(--orange)" strokeWidth="2.4" strokeLinecap="round" />
        </g>
      </svg>
    );
  }
  // A pencil drawing a squiggle.
  return (
    <svg className={styles.anim} viewBox="0 0 24 24" aria-hidden="true">
      <path
        className={styles.squiggle}
        d="M3 20 q2.5-3 5 0 t5 0 t5 0"
        fill="none"
        stroke="var(--green)"
        strokeWidth="2"
        strokeLinecap="round"
      />
      <g className={styles.pencil}>
        <g transform="translate(12 10) rotate(40)">
          <rect x="-2.6" y="-9" width="5.2" height="13" rx="1.2" fill="var(--orange)" />
          <rect x="-2.6" y="-9" width="5.2" height="3" rx="1" fill="var(--pink)" />
          <path d="M-2.6 4 L0 8.5 L2.6 4 Z" fill="var(--orange-tint)" />
          <path d="M-0.9 7 L0 8.5 L0.9 7 Z" fill="var(--ink)" />
        </g>
      </g>
    </svg>
  );
}

// A finished step: a green tick that pops in as the drawing shrinks out.
function Tick() {
  return (
    <svg className={styles.tick} viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="12" cy="12" r="10" fill="var(--green-tint)" />
      <path
        d="M7.5 12.5l3 3 6-6.5"
        fill="none"
        stroke="var(--green-deep)"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function resolveKind(step: ThinkingStep): StepKind {
  if (step.kind) return step.kind;
  const label = step.label.toLowerCase();
  if (
    label.includes('word') ||
    label.includes('write') ||
    label.includes('putting') ||
    label.includes('simpl')
  ) {
    return 'write';
  }
  if (label.includes('ready')) {
    return 'ready';
  }
  return 'search';
}

export default function ThinkingSteps({ steps, slow = false }: Props) {
  return (
    <div className={styles.wrap} data-inspect="ThinkingSteps">
      <ol className={styles.steps}>
        {steps.map((step, index) => {
          const kind = resolveKind(step);
          return (
            <li key={index} className={`body-s ${styles.step} ${styles[step.state]}`}>
              <span className={styles.icon}>
                <StepIcon kind={kind} />
                <Tick />
              </span>
              {step.label}
              {step.state === 'done' && <span className="visually-hidden"> (done)</span>}
            </li>
          );
        })}
        {slow && (
          <li className={`body-s ${styles.step} ${styles.slow}`}>
            <span className={styles.icon}>
              {/* A clock whose hand goes round. */}
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <circle
                  cx="12"
                  cy="12"
                  r="9.5"
                  fill="var(--orange-tint)"
                  stroke="var(--orange)"
                  strokeWidth="1.8"
                />
                <path d="M12 12V7" stroke="var(--ink)" strokeWidth="2" strokeLinecap="round" />
                <path className={styles.hand} d="M12 12h4" stroke="var(--pink)" strokeWidth="2" strokeLinecap="round" />
              </svg>
            </span>
            Still working on it. Just a few more moments.
          </li>
        )}
      </ol>
    </div>
  );
}
