import { BookX, Cpu, ShieldCheck } from 'lucide-react';
import { useMemo, type CSSProperties, type ReactNode } from 'react';
import Button from '../../../shared/components/Button';
import MarkdownRenderer from '../../../shared/components/MarkdownRenderer';
import { answeredBy } from '../answeredBy';
import SourceLine from './SourceLine';
import styles from './TutorAnswer.module.css';

type Props = {
  // Plain text with blank lines between blocks. "## " starts a heading,
  // "### " a sub-heading, "- " a list item, and **two stars** mark a key term.
  text: string
  provisional?: string
  previewMode?: boolean
  source?: { label: string; detail: string }
  // Textbook pages were sent, and the online model said it used none: the answer is from its
  // general knowledge, so the student is told to check it (#139).
  notFromBooks?: boolean
  // The model that wrote it, shown under the answer: DeepSeek online, or Ollama on the laptop.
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
  // Shown above Hear Again: the questions to ask next, on the latest answer.
  beforeActions?: ReactNode
  // A guardrail took the model's answer back: `text` is the reply that replaced it.
  withdrawn?: boolean
  // Fading out, just before it is replaced.
  fading?: boolean
  // Shown above the answer: the question held personal details (once a chat).
  note?: string
}

// No bubble: the answer is the page.
export default function TutorAnswer({
  text,
  provisional,
  previewMode,
  source,
  notFromBooks = false,
  model,
  speaking = false,
  spokenWord = -1,
  onHearAgain,
  onStop,
  onExplainSimpler,
  busy = false,
  fresh = false,
  beforeActions,
  withdrawn = false,
  fading = false,
  note,
}: Props) {
  const blocks = useMemo(() => text.split(/\n{2,}/), [text])
  const writer = answeredBy(model)
  // Never with a book line: an answer that cites a page used it.
  const unsourced = notFromBooks && !source
  const hasActions = onHearAgain || onExplainSimpler
  const body = speaking ? `text weight-medium ${styles.body} ${styles.speaking} speaking` : `text weight-medium ${styles.body}`
  return (
    <article
      className={[styles.answer, fresh && styles.fresh, fading && styles.fading].filter(Boolean).join(' ')}
      style={{ '--blocks': Math.min(blocks.length, 6) } as CSSProperties}
      aria-label="Tutor's answer"
      data-inspect="TutorAnswer"
      data-answer-start="true"
      data-speaking={speaking ? 'true' : undefined}
    >
      {note && (
        <p className={`caption ${styles.note}`} data-inspect="PersonalDetailsNote">
          <ShieldCheck aria-hidden="true" />
          {note}
        </p>
      )}

      {/* Screen readers hear that the answer they were reading was taken back. */}
      {withdrawn && <span className="visually-hidden" role="status">The answer was replaced.</span>}

      <div className={body}>
        {previewMode || provisional ? (
          <>
            <div aria-hidden={provisional ? 'true' : undefined}>
              <MarkdownRenderer
                content={text + (provisional ?? '')}
                className={styles.previewWords}
                activeWordIndex={speaking ? spokenWord : undefined}
                spokenWord={speaking ? spokenWord : undefined}
              />
            </div>
            {provisional && <span className="visually-hidden">{text}</span>}
          </>
        ) : (
          <MarkdownRenderer
            content={text}
            activeWordIndex={speaking ? spokenWord : undefined}
            spokenWord={speaking ? spokenWord : undefined}
          />
        )}
      </div>

      {(source || unsourced || writer) && (
        <div className={styles.metaRow}>
          {source && <SourceLine label={source.label} detail={source.detail} />}
          {unsourced && (
            <p className={`text-sm ${styles.notFromBooks}`} data-inspect="NotFromBooks">
              <BookX aria-hidden="true" />
              Not from your textbook. Check it with your book or teacher.
            </p>
          )}
          {(source || unsourced) && writer && (
            <span className={styles.metaDivider} aria-hidden="true">
              ·
            </span>
          )}
          {writer && (
            <p className={`caption ${styles.answeredBy}`} data-inspect="AnsweredBy" title={model}>
              <Cpu aria-hidden="true" />
              Answered by {writer}
            </p>
          )}
        </div>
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

      {beforeActions}
    </article>
  )
}
