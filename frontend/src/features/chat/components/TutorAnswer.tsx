import { Cpu } from 'lucide-react';
import { useMemo, type CSSProperties } from 'react';
import Button from '../../../shared/components/Button';
import { parseAnswer, type Block, type Piece } from '../../../shared/utils/answerText';
import { answeredBy } from '../answeredBy';
import SourceLine from './SourceLine';
import styles from './TutorAnswer.module.css';

type Props = {
  // Plain text with blank lines between blocks. "## " starts a heading,
  // "### " a sub-heading, "- " a list item, and **two stars** mark a key term.
  text: string
  source?: { label: string; detail: string }
  // The model that wrote it. Shown to developers only: which model answers, online or on the
  // laptop, is not yet decided for students.
  model?: string
  speaking?: boolean
  // While speaking: the word the voice is on, counted through the whole
  // answer from 0. Before the first word it is -1.
  spokenWord?: number
  onHearAgain?: () => void
  onStop?: () => void
  onExplainSimpler?: () => void
  // True while another answer is being worked on.
  busy?: boolean
  // Just arrived: its paragraphs fade up one after another.
  fresh?: boolean
}

// While the tutor speaks, the words still to come are grey, the word being
// said is marked and the words already said are back to normal.
function wordClass(word: number, spokenWord: number | undefined) {
  if (spokenWord === undefined || spokenWord < 0 || word > spokenWord) return styles.word
  return word === spokenWord ? `${styles.word} ${styles.now}` : `${styles.word} ${styles.said}`
}

function inline(pieces: Piece[], spokenWord: number | undefined) {
  return pieces.map((piece, index) => {
    const words =
      piece.word === undefined ? (
        piece.text
      ) : (
        <span key={index} className={wordClass(piece.word, spokenWord)}>
          {piece.text}
        </span>
      )
    return piece.term ? (
      <strong key={index} className={styles.term}>
        {words}
      </strong>
    ) : (
      words
    )
  })
}

function block({ kind, lines }: Block, index: number, spokenWord: number | undefined) {
  const firstLine = lines[0] ?? [];
  if (kind === 'subheading') {
    return (
      <h4 key={index} className="h6">
        {inline(firstLine, spokenWord)}
      </h4>
    );
  }
  if (kind === 'heading') {
    return (
      <h3 key={index} className="h5">
        {inline(firstLine, spokenWord)}
      </h3>
    );
  }
  if (kind === 'list') {
    return (
      <ul key={index} className={styles.list}>
        {lines.map((line, item) => (
          <li key={item}>{inline(line, spokenWord)}</li>
        ))}
      </ul>
    );
  }
  return <p key={index}>{inline(firstLine, spokenWord)}</p>;
}

// No bubble: the answer is the page.
export default function TutorAnswer({
  text,
  source,
  model,
  speaking = false,
  spokenWord = -1,
  onHearAgain,
  onStop,
  onExplainSimpler,
  busy = false,
  fresh = false,
}: Props) {
  const blocks = useMemo(() => parseAnswer(text), [text])
  const writer = import.meta.env.DEV ? answeredBy(model) : null
  const hasActions = onHearAgain || onExplainSimpler
  const body = speaking ? `text weight-medium ${styles.body} ${styles.speaking}` : `text weight-medium ${styles.body}`
  return (
    <article
      className={[styles.answer, fresh && styles.fresh].filter(Boolean).join(' ')}
      style={{ '--blocks': Math.min(blocks.length, 6) } as CSSProperties}
      aria-label="Tutor's answer"
      data-inspect="TutorAnswer"
    >
      <div className={body}>{blocks.map((item, index) => block(item, index, speaking ? spokenWord : undefined))}</div>

      {source && <SourceLine label={source.label} detail={source.detail} />}

      {writer && (
        <p className={`caption ${styles.answeredBy}`} data-inspect="AnsweredBy">
          <Cpu aria-hidden="true" />
          Answered by {writer}
        </p>
      )}

      {hasActions && (
        <div className={styles.actions}>
          {onHearAgain && (
            <Button
              variant="text"
              className={`${styles.speak} ${speaking ? styles.isSpeaking : styles.isIdle}`}
              onClick={speaking ? onStop : onHearAgain}
              aria-label={speaking ? 'Stop' : 'Hear Again'}
            >
              <span className={styles.speakIcon} aria-hidden="true">
                <svg className={styles.iconStop} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <rect x="5" y="5" width="14" height="14" rx="3" />
                </svg>
                <svg className={styles.iconHear} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M11 5 6 9H3v6h3l5 4z" />
                  <path className={styles.wave1} d="M15.5 8.5a5 5 0 0 1 0 7" />
                  <path className={styles.wave2} d="M18.5 5.5a9 9 0 0 1 0 13" />
                </svg>
              </span>
              <span key={speaking ? 'stop' : 'hear'} className={styles.speakLabel} aria-hidden="true">
                {speaking ? 'Stop' : 'Hear Again'}
              </span>
              {speaking && (
                <span className={styles.bars} aria-hidden="true">
                  <i />
                  <i />
                  <i />
                </span>
              )}
            </Button>
          )}
          {onExplainSimpler && (
            <Button variant="text" className={styles.simpler} onClick={onExplainSimpler} busy={busy}>
              <svg className={styles.sparkle} viewBox="0 0 24 24" aria-hidden="true">
                <path d="M12 3 Q12 12 21 12 Q12 12 12 21 Q12 12 3 12 Q12 12 12 3 Z" fill="#FFC529" stroke="#E5A800" strokeWidth="1.5" strokeLinejoin="round" />
              </svg>
              Make It Simpler
            </Button>
          )}
        </div>
      )}
    </article>
  )
}
